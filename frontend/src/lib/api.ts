import type { AgentEvent, Build, ConvergenceEvent, ConvergenceResult, ConvergenceRow, FeaEstimateAnswer, FeaLoad, FeaResult, FitResult, FixOutcome, GenEvent, GenRequest, GenResult, Health, OptimizeEvent, OptimizeResult, Material, Message, ModalResult, Project, ProjectSummary, ReqCheck, ReqSaid, ReqState, Requirements, SavedComponent, ShareLink, SolveEvent, SharedCheck, SharedDesign, Spec, StepImportResult, TemplateDef, Version, Views } from "./types";

export class ApiError extends Error {
  constructor(message: string, public errors: string[] = [], public status = 0) { super(message); }
}

// ---- per-browser identity & optional bring-your-own-key
// The workspace id is an anonymous random id (not authentication) that keeps visitors of a
// public deployment from seeing each other's projects.
let userKey: string | null = null;
let keyProvider = "anthropic";
/** The visitor's key and which provider it is for (an id from /api/health; the server maps it to
 *  an address, never this page). */
export function setUserKey(k: string | null, provider = "anthropic") {
  userKey = k && k.trim() ? k.trim() : null;
  keyProvider = provider || "anthropic";
}

// 128 random bits as hex. crypto.getRandomValues also works where crypto.randomUUID doesn't
// (pages not served over HTTPS or from localhost).
function randomId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

// Without storage (private mode, blocked storage) the id lives for this page only: never the
// shared "local" workspace, which on a public server would mix visitors' projects.
let memoryId: string | null = null;

function clientId(): string {
  try {
    let id = localStorage.getItem("forge.client");
    if (!id) {
      id = randomId();
      localStorage.setItem("forge.client", id);
    }
    return id;
  } catch {
    try {
      return (memoryId ??= randomId());
    } catch {
      return "local";
    }
  }
}

export function baseHeaders(withKey = false): Record<string, string> {
  const h: Record<string, string> = {};
  const id = clientId();
  if (id !== "local") h["X-Forge-Client"] = id;
  if (withKey && userKey) {
    if (keyProvider === "anthropic") h["X-Anthropic-Key"] = userKey;
    else { h["X-LLM-Provider"] = keyProvider; h["X-LLM-Key"] = userKey; }
  }
  return h;
}

// The request never got an answer. On a developer's machine the usual cause is that the backend
// isn't started; on the website it is the visitor's connection or a restart of the server.
function unreachable(): string {
  const local = typeof location !== "undefined" && /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  return local ? "Cannot reach the FORGE backend. Is it running?"
    : "Cannot reach the FORGE server. Check your connection and try again in a moment.";
}

/** `fetch`, asked again when the server says this address has too many requests in progress. Several visitors can share an
 *  address (a school, an office), and that refusal comes before any work starts, so asking again is safe. The per-minute
 *  limits also answer 429, but without Retry-After: those are told to the visitor at once. */
const BUSY_WAITS_MS = [2000, 4000, 8000, 10000];
export async function patient(url: string, init: RequestInit): Promise<Response> {
  for (let n = 0; ; n++) {
    const res = await fetch(url, init);
    if (res.status !== 429 || !res.headers.has("Retry-After") || n >= BUSY_WAITS_MS.length) return res;
    await new Promise<void>((done, stop) => {
      const quit = () => { clearTimeout(t); stop(init.signal?.reason ?? new DOMException("Aborted", "AbortError")); };
      const t = setTimeout(() => { init.signal?.removeEventListener("abort", quit); done(); }, BUSY_WAITS_MS[n]);
      if (init.signal?.aborted) quit(); else init.signal?.addEventListener("abort", quit, { once: true });
    });
  }
}

async function req<T>(path: string, init?: RequestInit, withKey = false): Promise<T> {
  let res: Response;
  try {
    res = await patient(`/api${path}`, { ...init, headers: { "Content-Type": "application/json", ...baseHeaders(withKey), ...(init?.headers || {}) } });
  } catch {
    throw new ApiError(unreachable());
  }
  if (!res.ok) {
    let body: { error?: string; errors?: string[]; detail?: unknown } = {};
    try { body = await res.json(); } catch { /* not json */ }
    const detail = Array.isArray(body.detail) ? body.detail.map((d: { msg?: string }) => d.msg).join("; ") : (body.detail as string | undefined);
    throw new ApiError(body.error || detail || `Request failed (${res.status})`, body.errors || [], res.status);
  }
  return res.json() as Promise<T>;
}

async function text(path: string, init?: RequestInit): Promise<string> {
  const res = await fetch(`/api${path}`, { ...init, headers: { "Content-Type": "application/json", ...baseHeaders() } });
  if (!res.ok) throw new ApiError(`Request failed (${res.status})`, [], res.status);
  return res.text();
}

const post = <T>(path: string, body?: unknown, withKey = false) =>
  req<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) }, withKey);

/** POST that answers with NDJSON: calls `onEvent` for each line as it arrives. */
async function ndjson<T>(path: string, body: unknown, onEvent: (e: T) => void, signal?: AbortSignal, withKey = false): Promise<void> {
  let res: Response;
  try {
    res = await patient(`/api${path}`, { method: "POST", body: JSON.stringify(body), signal,
      headers: { "Content-Type": "application/json", ...baseHeaders(withKey) } });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError(unreachable());
  }
  if (!res.ok || !res.body) {
    let b: { error?: string; errors?: string[]; detail?: unknown } = {};
    try { b = await res.json(); } catch { /* not json */ }
    const detail = Array.isArray(b.detail) ? b.detail.map((d: { msg?: string }) => d.msg).join("; ") : (b.detail as string | undefined);
    throw new ApiError(b.error || detail || `Request failed (${res.status})`, b.errors || [], res.status);
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    buf += dec.decode(value, { stream: !done });
    let i: number;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) onEvent(JSON.parse(line) as T);
    }
    if (done) break;
  }
  if (buf.trim()) onEvent(JSON.parse(buf) as T);
}

type FeaGravity = { g: number; direction?: [number, number, number] };
type FeaBody = { spec: Spec; component?: string; fixtures: number[]; sliders?: number[]; loads: FeaLoad[]; quality: string;
                gravity?: FeaGravity; cases?: { name: string; loads: FeaLoad[]; gravity?: FeaGravity }[] };

export const api = {
  health: () => req<Health>("/health"),
  templates: () => req<TemplateDef[]>("/templates"),
  materials: () => req<Material[]>("/materials"),
  build: (spec: Spec) => post<Build>("/build", { spec }),
  everyday: () => req<{ count: number; groups: { label: string; items: { id: string; label: string; prompt: string }[] }[] }>("/everyday"),
  /** The one part FORGE's own rules make at once from these words, or null: then it is a machine, for the model. */
  partOffer: (text: string) => post<{ part: { label: string } | null }>("/everyday/offer", { text }),
  resizeEveryday: (spec: Spec, sizes: Record<string, number>) => post<{ spec: Spec; notes: string[] }>("/everyday/resize", { spec, sizes }),
  validate: (spec: Spec) => post<{ ok: boolean; errors?: string[] }>("/validate", { spec }),
  drawing: (spec: Spec) => post<Views>("/drawing", { spec }),
  note: (pid: string, content: string) => post<{ project: Project; reply: Message }>(`/projects/${pid}/notes`, { content, kind: "fea" }),
  importNote: (pid: string, content: string) => post<{ project: Project; reply: Message }>(`/projects/${pid}/notes`, { content, kind: "import" }),
  feaSuggest: (spec: Spec) => post<{ component: string; fixtures: number[]; load_faces: number[]; direction: [number, number, number] | "normal"; description: string }>("/fea/suggest", { spec }),
  optimize: (body: { spec: Spec; load_n: number; target_sf: number; param?: string; max_deflection_mm?: number }) => post<OptimizeResult>("/optimize", body),
  /** Streams the sizing search: `onEvent` sees each FEA run as it finishes; resolves with the result. */
  optimizeStream: async (body: { spec: Spec; load_n: number; target_sf: number; param?: string; max_deflection_mm?: number },
                         onEvent: (e: OptimizeEvent) => void): Promise<OptimizeResult> => {
    let result: OptimizeResult | null = null;
    let err: ApiError | null = null;
    await ndjson<OptimizeEvent>("/optimize/stream", body, (e) => {
      if (e.type === "result") result = e.data;
      else if (e.type === "error") err = new ApiError(e.message, e.errors);
      else onEvent(e);
    });
    if (err) throw err;
    if (!result) throw new ApiError("The sizing stream ended without a result.");
    return result;
  },
  fea: (body: FeaBody & { project_id?: string; version_id?: string; description?: string }, signal?: AbortSignal) =>
    req<FeaResult>("/fea", { method: "POST", body: JSON.stringify(body), signal }),
  /** A first estimate of the analysis: the coarse mesh's figures and verdict, whatever mesh `body` names (and how long
   *  the fine check is expected to take, when the server has timed some). One coarse solve; nothing of it is stored. */
  feaEstimate: (body: FeaBody, signal?: AbortSignal) => req<FeaEstimateAnswer>("/fea/estimate", { method: "POST", body: JSON.stringify(body), signal }),
  /** Make (or fetch) the read-only link to the project's current version. */
  putRequirements: (pid: string, requirements: Requirements | null) =>
    req<ReqState>(`/projects/${pid}/requirements`, { method: "PUT", body: JSON.stringify({ requirements }) }),
  sayRequirements: (pid: string, text: string) => post<ReqSaid>(`/projects/${pid}/requirements/text`, { text }),
  /** The current version against the requirements; `runLoad` also runs the fine-mesh FEA (a minute or more). */
  checkRequirements: (pid: string, runLoad: boolean) => post<ReqCheck>(`/projects/${pid}/requirements/check`, { run_load: runLoad }),
  /** "Meet the requirements": a deterministic search with finite elements (minutes). Aborting stops it. */
  solveRequirements: (pid: string, onEvent: (e: SolveEvent) => void, signal: AbortSignal) =>
    ndjson<SolveEvent>(`/projects/${pid}/requirements/solve`, {}, onEvent, signal),
  /** The user's own language model designs for the requirements: their key goes with this request only. */
  designForMe: (pid: string, onEvent: (e: AgentEvent) => void, signal: AbortSignal) =>
    ndjson<AgentEvent>(`/projects/${pid}/design`, {}, onEvent, signal, true),
  shareProject: (pid: string) => post<ShareLink>(`/projects/${pid}/share`, {}),
  projectShares: (pid: string) => req<{ shares: ShareLink[] }>(`/projects/${pid}/share`),
  stopSharing: (pid: string) => req<{ revoked: number }>(`/projects/${pid}/share`, { method: "DELETE" }),
  /** What a share link shows (public, read-only). */
  shared: (token: string) => req<SharedDesign>(`/share/${encodeURIComponent(token)}`),
  sharedRequirements: (token: string) => req<SharedCheck>(`/share/${encodeURIComponent(token)}/requirements`),
  /** Read a STEP part, recognise its holes, design a plate that bolts to it. */
  importStep: (body: { filename: string; data_b64: string; pattern?: number; thickness?: number; screw?: string }) =>
    post<StepImportResult>("/import/step", body),
  /** ISO 286 limits and clearances of a fit written like "25 H7/g6". */
  fit: (fit: string) => post<FitResult>("/fits", { fit }),
  /** Natural frequencies and mode shapes; no fixtures means the part is free in space. */
  feaModal: (body: { spec: Spec; component?: string; fixtures: number[]; sliders?: number[]; quality: string; modes?: number }) =>
    post<ModalResult>("/fea/modal", body),
  /** The same analysis on coarse, normal and fine meshes; `onRow` sees each as it finishes. */
  feaConvergence: async (body: FeaBody, onRow: (r: ConvergenceRow) => void): Promise<ConvergenceResult> => {
    let result: ConvergenceResult | null = null;
    let err: ApiError | null = null;
    await ndjson<ConvergenceEvent>("/fea/convergence", body, (e) => {
      if (e.type === "result") result = e.data;
      else if (e.type === "error") err = new ApiError(e.message, e.errors);
      else onRow(e);
    });
    if (err) throw err;
    if (!result) throw new ApiError("The convergence stream ended without a result.");
    return result;
  },
  /** Streams a generative-design run: `onEvent` sees phases, iterations and live shapes; resolves
   *  with the verified result. Aborting `signal` cancels the run on the server. */
  generativeStream: async (body: GenRequest, onEvent: (e: GenEvent) => void, signal?: AbortSignal): Promise<GenResult> => {
    let result: GenResult | null = null;
    let err: ApiError | null = null;
    await ndjson<GenEvent>("/generative/stream", body, (e) => {
      if (e.type === "result") result = e.data;
      else if (e.type === "error") err = new ApiError(e.message, e.errors);
      else onEvent(e);
    }, signal);
    if (err) throw err;
    if (!result) throw new ApiError("The generative stream ended without a result.");
    return result;
  },
  generativeExportUrl: (job: string, fmt: "stl" | "3mf" | "step") => `/api/generative/${job}/export.${fmt}`,
  generativeResult: (job: string) => req<GenResult>(`/generative/${job}`),
  projects: () => req<ProjectSummary[]>("/projects"),
  project: (id: string) => req<Project>(`/projects/${id}`),
  createProject: (body: { name?: string; template?: string; preset?: boolean; spec?: Spec }) =>
    post<{ project: Project; build: Build | null }>("/projects", body),
  rename: (id: string, name: string) => req<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  deleteProject: (id: string) => req<{ ok: boolean }>(`/projects/${id}`, { method: "DELETE" }),
  projectBuild: (id: string, versionId?: string) =>
    req<{ build: Build | null; version?: Version }>(`/projects/${id}/build${versionId ? `?version_id=${versionId}` : ""}`),
  newVersion: (id: string, spec: Spec, message: string, source: "manual" | "solver" = "manual") =>
    post<{ project: Project; version: Version; build: Build }>(`/projects/${id}/versions`, { spec, message, source }),
  setHead: (id: string, versionId: string) =>
    post<{ project: Project; version: Version; build: Build }>(`/projects/${id}/head`, { version_id: versionId }),
  restore: (id: string, versionId: string) =>
    post<{ project: Project; version: Version; build: Build }>(`/projects/${id}/restore/${versionId}`),
  chat: (id: string, message: string) =>
    post<{ project: Project; reply: Message; build: Build | null; version: Version | null }>(`/projects/${id}/chat`, { message }, true),
  /** Design review: fix every warning that needs no decision, or one option of one check. */
  fix: (id: string, body: { check_id?: string; option?: number; expect?: string }) =>
    post<{ project: Project; reply: Message; build: Build | null; version: Version | null; outcome: FixOutcome }>(`/projects/${id}/fix`, body),
  checkKey: () => post<{ ok: boolean; model?: string; label?: string; error?: string }>("/llm/check", {}, true),
  components: () => req<SavedComponent[]>("/components"),
  saveComponent: (name: string, spec: Spec) => post<SavedComponent>("/components", { name, spec }),
  deleteComponent: (id: string) => req<{ ok: boolean }>(`/components/${id}`, { method: "DELETE" }),
  /** Kernel-rendered isometric hidden-line SVG (cached server-side by spec hash). */
  projectThumbnail: (pid: string, versionId: string) => text(`/projects/${pid}/thumbnail?version_id=${versionId}`),
  specThumbnail: (spec: Spec) => text("/thumbnail", { method: "POST", body: JSON.stringify({ spec }) }),
  exportUrl: (pid: string, vid: string, fmt: string, component?: string) =>
    `/api/projects/${pid}/versions/${vid}/export/${fmt}${component ? `?component=${encodeURIComponent(component)}` : ""}`,
};

export function decodeF32(b64: string): Float32Array {
  const bin = atob(b64); const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Float32Array(buf.buffer);
}
export function decodeU32(b64: string): Uint32Array {
  const bin = atob(b64); const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Uint32Array(buf.buffer);
}
