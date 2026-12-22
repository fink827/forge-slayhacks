// What the part must do: the project's requirements and the checker's verdict on the current version.
import type { StateCreator } from "zustand";
import { api } from "../api";
import type { AgentResult, AgentStep, Project, ReqCheck, Requirements, SolveResult, SolveStep } from "../types";
import type { ForgeState } from "./index";
import { errOf } from "./util";

/** What a verdict belongs to: one version and one set of requirements. Another key, another verdict. */
export const reqKey = (p: Project | null) =>
  p?.requirements && p.head_version_id ? `${p.id}|${p.head_version_id}|${JSON.stringify(p.requirements)}` : null;

export interface SolveState {
  /** the version and requirements it started from: its result is only offered while they are current */
  key: string; running: boolean; working: string; steps: SolveStep[]; result: SolveResult | null; error: string | null; abort: AbortController;
}

export interface AgentState {
  pid: string; ai: string; running: boolean; working: string; steps: AgentStep[]; result: AgentResult | null; error: string | null; abort: AbortController;
}

export interface ReqSlice {
  agent: AgentState | null;
  startAgent: (ai: string) => Promise<void>;
  endAgent: () => void;
  solve: SolveState | null;
  startSolve: () => Promise<void>;
  /** stop a running solve, or put its result away */
  endSolve: () => void;
  keepSolve: () => Promise<void>;
  reqs: {
    /** the last verdict and the key it is for: show it only while `key` is still `reqKey(project)` */
    check: ReqCheck | null; key: string | null;
    checking: string | null; failed: string | null;
    /** the key whose strength check (fine-mesh FEA) is running */
    load: string | null; loadError: string | null;
    saving: boolean; said: { pid: string; unread: string[]; notes: string[] } | null;
  };
  checkRequirements: (runLoad?: boolean) => Promise<void>;
  sayRequirements: (text: string) => Promise<boolean>;
  putRequirements: (r: Requirements | null) => Promise<boolean>;
}

export const REQ0: ReqSlice["reqs"] = { check: null, key: null, checking: null, failed: null, load: null, loadError: null, saving: false, said: null };

export const createReqSlice: StateCreator<ForgeState, [], [], ReqSlice> = (set, get) => {
  const patch = (r: Partial<ReqSlice["reqs"]>) => set({ reqs: { ...get().reqs, ...r } });
  const saved = (id: string, requirements: Requirements | null, text: string | null) => {
    const p = get().project;
    if (p?.id === id) set({ project: { ...p, requirements, requirements_text: text } });
  };
  return {
    reqs: REQ0,
    solve: null,
    agent: null,
    startAgent: async (ai) => {
      const p = get().project;
      if (!p || !reqKey(p) || get().agent?.running) return;
      const abort = new AbortController();
      const upd = (x: Partial<AgentState>) => { const s = get().agent; if (s?.abort === abort) set({ agent: { ...s, ...x } }); };
      set({ agent: { pid: p.id, ai, running: true, working: "Starting", steps: [], result: null, error: null, abort } });
      try {
        await api.designForMe(p.id, (e) => {
          if (get().agent?.abort !== abort) return;
          if (e.type === "working") upd({ working: e.text });
          else if (e.type === "step") upd({ steps: [...(get().agent?.steps ?? []), e] });
          else if (e.type === "error") upd({ error: e.message });
          else {
            const r = e.data;
            upd({ result: r });
            const now = get().project;
            if (now?.id !== p.id) return;
            if (r.build && now.head_version_id === p.head_version_id) {
              set({ project: r.project, build: r.build, selection: null, measure: [] });
              if (r.check) patch({ check: r.check, key: reqKey(r.project) });
            } else set({ project: { ...now, versions: r.project.versions } });
            get().refreshLists();
          }
        }, abort.signal);
        if (get().agent?.abort === abort && !get().agent?.result && !get().agent?.error) upd({ error: "The connection ended before the model did. Try again." });
      } catch (e) { if (!abort.signal.aborted) upd({ error: errOf(e).message }); }
      upd({ running: false });
    },
    endAgent: () => { get().agent?.abort.abort(); set({ agent: null }); },
    startSolve: async () => {
      const p = get().project;
      const key = reqKey(p);
      if (!p || !key || get().solve?.running) return;
      const abort = new AbortController();
      const upd = (x: Partial<SolveState>) => { const s = get().solve; if (s?.abort === abort) set({ solve: { ...s, ...x } }); };
      set({ solve: { key, running: true, working: "Starting", steps: [], result: null, error: null, abort } });
      try {
        await api.solveRequirements(p.id, (e) => {
          if (e.type === "working") upd({ working: e.text });
          else if (e.type === "step") upd({ steps: [...(get().solve?.steps ?? []), e] });
          else if (e.type === "result") upd({ result: e.data });
          else upd({ error: e.message });
        }, abort.signal);
        if (get().solve?.abort === abort && !get().solve?.result && !get().solve?.error) upd({ error: "The connection ended before the search did. Try again." });
      } catch (e) { if (!abort.signal.aborted) upd({ error: errOf(e).message }); }
      upd({ running: false });
    },
    endSolve: () => { get().solve?.abort.abort(); set({ solve: null }); },
    keepSolve: async () => {
      const s = get().solve, p = get().project;
      if (!s?.result || !p || s.key !== reqKey(p) || get().busy) return;
      const r = s.result;
      const message = `Meet the requirements: ${r.verdict.met} of ${r.verdict.total} met. ${r.steps.filter((x) => x.changed).map((x) => x.title).join("; ")}`.slice(0, 500);
      if (await get().commitSpec(r.spec, message, "solver")) set({ solve: null });
    },
    checkRequirements: async (runLoad = false) => {
      const p = get().project;
      const key = reqKey(p);
      if (!p || !key || (runLoad ? get().reqs.load : get().reqs.checking === key)) return;
      patch(runLoad ? { load: key, loadError: null } : { checking: key, failed: null });
      try {
        const check = await api.checkRequirements(p.id, runLoad);
        // the design or the requirements may have changed meanwhile: then this is not the current verdict
        if (reqKey(get().project) === key && check.version?.id === p.head_version_id) patch({ check, key });
      } catch (e) {
        const { message, errors } = errOf(e);
        if (reqKey(get().project) === key) patch({ [runLoad ? "loadError" : "failed"]: [message, ...errors.filter((x) => x !== message)].join(" ") });
      }
      if (runLoad) patch({ load: null });
      else if (get().reqs.checking === key) patch({ checking: null });
    },
    sayRequirements: async (text) => {
      const p = get().project;
      if (!p || !text.trim() || get().reqs.saving) return false;
      patch({ saving: true, said: null });
      let ok = false;
      try {
        const r = await api.sayRequirements(p.id, text.trim());
        ok = Object.keys(r.added).length > 0;
        saved(p.id, r.requirements, r.text);
        patch({ said: { pid: p.id, unread: r.unread, notes: r.notes } });
      } catch (e) { set({ error: errOf(e) }); }
      patch({ saving: false });
      return ok;
    },
    putRequirements: async (requirements) => {
      const p = get().project;
      if (!p || get().reqs.saving) return false;
      patch({ saving: true, said: null });
      let ok = false;
      try {
        const r = await api.putRequirements(p.id, requirements);
        saved(p.id, r.requirements, r.text);
        ok = true;
      } catch (e) { set({ error: errOf(e) }); }
      patch({ saving: false });
      return ok;
    },
  };
};
