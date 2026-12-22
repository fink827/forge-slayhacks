import type { Build, Change, Project, Spec } from "./common";

// What a part must do, and the checker's verdict on one version (backend/forge/requirements.py).
export interface Load { load_kg?: number; force_n?: number; min_safety_factor?: number; max_deflection_mm?: number }
export interface Requirements {
  part_type?: string; material?: string; max_mass_g?: number; min_mass_g?: number;
  max_size_mm?: number[]; min_size_mm?: number[]; load?: Load;
  no_failed_checks?: boolean; no_warnings?: boolean; checks_pass?: string[];
  params?: Record<string, unknown>; derived?: Record<string, unknown>;
}
/** `passed` null: not checked on this version yet (the load needs a finite-element run). */
export interface ReqRow { requirement: string; wanted: string; measured: string | null; passed: boolean | null; how: string }
export interface ReqState { requirements: Requirements | null; text: string | null; words: string[] }
export interface ReqCheck extends ReqState {
  version: { id: string; number: number } | null;
  results: ReqRow[]; met: number; total: number; unchecked: number; passed: boolean;
  /** the load's result on an earlier version: only ever shown as that version's */
  earlier: { version: number | null; rows: ReqRow[] } | null;
  error: string | null; errors: string[];
}
/** The requirements a share link carries, checked on the shared version. */
export type SharedCheck = Pick<ReqCheck, "results" | "met" | "total" | "unchecked" | "passed" | "error" | "errors"> & { version: number };
export interface ReqSaid extends ReqState { added: Requirements; unread: string[]; notes: string[] }
/** "Meet the requirements" (backend/forge/solve.py, no AI). `passed` is the checker's verdict on the final part. */
export interface SolveStep { title: string; detail: string; changes: Change[]; changed: boolean }
export interface SolveResult {
  passed: boolean; changed: boolean; spec: Spec; changes: Change[]; steps: SolveStep[]; why: string[]; seconds: number;
  verdict: { met: number; total: number; results: ReqRow[] };
}
export type SolveEvent = { type: "working"; text: string } | ({ type: "step" } & SolveStep)
  | { type: "result"; data: SolveResult } | { type: "error"; message: string; errors: string[] };

/** "Design it for me": the steps of the user's language model, and the checker's verdict on what it saved. */
export interface AgentStep { tool: string; args: string; kind: "ok" | "bad" | "plain"; text: string }
export interface AgentResult {
  provider: string; model: string; version: { id: string; number: number };
  /** the user saved another version meanwhile, which stays the current one */
  kept_current: boolean;
  answer: string;
  /** numbers in the answer that no tool returned */
  unknown_numbers: string[];
  stopped_by: string | null; error: string | null; tokens: number; counts: { turns?: number; tool_calls?: number };
  check: ReqCheck | null; check_error: string | null; project: Project; build: Build | null;
}
export type AgentEvent = { type: "working"; text: string } | ({ type: "step" } & AgentStep)
  | { type: "result"; data: AgentResult } | { type: "error"; message: string; errors: string[] };
