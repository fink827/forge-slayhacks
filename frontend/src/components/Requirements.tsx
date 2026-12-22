"use client";
// What the part must do, checked on every version. Sentences are read by rules and every verdict is
// the server's deterministic checker (backend/forge/requirements.py). Only "Design it for me" uses a
// language model, the user's own, and it is judged by the same checker.
import { CheckCircle2, CircleDashed, Loader2, Pencil, Plus, Sparkles, X, XCircle } from "lucide-react";
import clsx from "clsx";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { activeAi } from "@/lib/llm";
import { reqKey, useForge } from "@/lib/store";
import type { Load, Material, ReqCheck, ReqRow, Requirements, SharedCheck } from "@/lib/types";
import { ChangeChips, Elapsed } from "./Assistant";

const CHIPS = [
  "Hold 8 kg with a safety factor of 2 and weigh under 20 g",
  "Fit in 80 x 60 x 60 mm and print without supports",
  "Hold 50 N, deflect less than 1 mm, no failed checks",
];

const LABEL: Record<string, string> = {
  part_type: "Part type", material: "Material", max_mass_g: "Mass, at most", min_mass_g: "Mass, at least",
  max_size_mm: "Overall size, at most", min_size_mm: "Overall size, at least",
  "load.min_safety_factor": "Safety factor under load", "load.max_deflection_mm": "Deflection under load",
  no_failed_checks: "No failed check", no_warnings: "No warning or failure", "checks_pass.orientation": "Prints without supports",
};
const label = (r: string) => LABEL[r] ?? r.replace(/^(params|derived|checks_pass)\./, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** "How it is measured" says that sides are compared largest first. */
const plain = (s: string) => s.replace(" (largest first)", "");

type Kind = "load" | "deflection" | "max_mass_g" | "min_mass_g" | "max_size_mm" | "min_size_mm" | "material" | "no_failed_checks" | "no_warnings" | "supports";
const KINDS: [Kind, string][] = [
  ["load", "Hold a load"], ["deflection", "Deflect at most"], ["max_mass_g", "Weigh at most"], ["min_mass_g", "Weigh at least"],
  ["max_size_mm", "Fit in"], ["min_size_mm", "Be at least this big"], ["material", "Be made of"],
  ["no_failed_checks", "Have no failed check"], ["no_warnings", "Have no warning"], ["supports", "Print without supports"],
];
/** The form that edits a row (rows without one, such as a part's own parameters, can only be removed). */
const FORM: Record<string, Kind> = { "load.min_safety_factor": "load", "load.max_deflection_mm": "deflection", max_mass_g: "max_mass_g",
  min_mass_g: "min_mass_g", max_size_mm: "max_size_mm", min_size_mm: "min_size_mm", material: "material" };

/** The requirements without one row of the table. */
function without(req: Requirements, row: string): Requirements | null {
  const out = JSON.parse(JSON.stringify(req)) as Record<string, unknown>;
  const dot = row.indexOf(".");
  const key = dot < 0 ? row : row.slice(0, dot), name = row.slice(dot + 1);
  if (dot < 0) delete out[key];
  else if (key === "checks_pass") {
    const left = (out[key] as string[]).filter((c) => c !== name);
    if (left.length) out[key] = left; else delete out[key];
  } else {
    const o = out[key] as Record<string, unknown>;
    delete o[name];
    if (key === "load" ? o.min_safety_factor == null && o.max_deflection_mm == null : !Object.keys(o).length) delete out[key];
  }
  return Object.keys(out).length ? (out as Requirements) : null;
}

const field = "h-7 min-w-0 rounded-md bg-white/[0.04] px-1.5 font-mono text-[12px] text-slate-100 ring-1 ring-white/10";
const primary = "inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md bg-accent px-2.5 text-[12px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500";

function RowForm({ start, req, materials, onDone }: { start: Kind; req: Requirements; materials: Material[]; onDone: () => void }) {
  const { putRequirements, reqs } = useForge();
  const [kind, setKind] = useState<Kind>(start);
  const ld = req.load;
  const [amount, setAmount] = useState(String(ld?.force_n ?? ld?.load_kg ?? 5));
  const [unit, setUnit] = useState<"kg" | "N">(ld?.force_n != null ? "N" : "kg");
  const [sf, setSf] = useState(String(ld?.min_safety_factor ?? 2));
  const [defl, setDefl] = useState(String(ld?.max_deflection_mm ?? 1));
  const [grams, setGrams] = useState(String((start === "min_mass_g" ? req.min_mass_g : req.max_mass_g) ?? 20));
  const [size, setSize] = useState(((start === "min_size_mm" ? req.min_size_mm : req.max_size_mm) ?? [100, 100, 100]).map(String));
  const [mat, setMat] = useState(req.material ?? "petg");
  const num = (s: string) => (s.trim() && Number(s) > 0 ? Number(s) : NaN);
  const force: Load = unit === "N" ? { force_n: num(amount) } : { load_kg: num(amount) };

  let next: Requirements;
  let values: number[] = [];
  if (kind === "load") {
    values = [num(amount), num(sf)];
    next = { ...req, load: { ...force, min_safety_factor: num(sf), ...(ld?.max_deflection_mm != null ? { max_deflection_mm: ld.max_deflection_mm } : {}) } };
  } else if (kind === "deflection") {
    values = [num(amount), num(defl)];
    next = { ...req, load: { ...force, ...(ld?.min_safety_factor != null ? { min_safety_factor: ld.min_safety_factor } : {}), max_deflection_mm: num(defl) } };
  } else if (kind === "max_mass_g" || kind === "min_mass_g") {
    values = [num(grams)];
    next = { ...req, [kind]: num(grams) };
  } else if (kind === "max_size_mm" || kind === "min_size_mm") {
    values = size.map(num);
    next = { ...req, [kind]: values };
  } else if (kind === "material") next = { ...req, material: mat };
  else if (kind === "supports") next = { ...req, checks_pass: [...new Set([...(req.checks_pass ?? []), "orientation"])] };
  else next = { ...req, [kind]: true };
  const ok = values.every((v) => Number.isFinite(v));
  const n = (v: string, set: (s: string) => void, name: string, w = "w-16") => (
    <input type="number" min={0} step="any" value={v} onChange={(e) => set(e.target.value)} aria-label={name} className={clsx(field, w)} />
  );
  const u = "text-[12px] text-slate-500";

  return (
    <form data-testid="req-form" className="mt-2 rounded-lg bg-white/[0.03] p-2.5 ring-1 ring-white/[0.08]"
      onSubmit={async (e) => { e.preventDefault(); if (ok && await putRequirements(next)) onDone(); }}>
      <div className="flex flex-wrap items-center gap-1.5">
        <select value={kind} onChange={(e) => setKind(e.target.value as Kind)} aria-label="Kind of requirement" className={field}>
          {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        {kind === "deflection" && <>{n(defl, setDefl, "Deflection in millimetres")}<span className={u}>mm under</span></>}
        {(kind === "load" || kind === "deflection") && <>
          {n(amount, setAmount, "Load")}
          <select value={unit} onChange={(e) => setUnit(e.target.value as "kg" | "N")} aria-label="Load unit" className={field}><option>kg</option><option>N</option></select>
        </>}
        {kind === "load" && <><span className={u}>safety factor</span>{n(sf, setSf, "Safety factor", "w-14")}</>}
        {(kind === "max_mass_g" || kind === "min_mass_g") && <>{n(grams, setGrams, "Mass in grams", "w-20")}<span className={u}>g</span></>}
        {(kind === "max_size_mm" || kind === "min_size_mm") && <>
          {size.map((v, i) => <span key={i} className="flex items-center gap-1">{i > 0 && <span className={u}>×</span>}{n(v, (s) => setSize(size.map((x, j) => (j === i ? s : x))), `Size ${i + 1} in millimetres`, "w-14")}</span>)}
          <span className={u}>mm</span></>}
        {kind === "material" && <select value={mat} onChange={(e) => setMat(e.target.value)} aria-label="Material" className={field}>{materials.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select>}
      </div>
      <div className="mt-2 flex items-center gap-2">
        <button type="submit" disabled={!ok || reqs.saving} className={primary}>Save</button>
        <button type="button" onClick={onDone} className="h-7 px-1.5 text-[12px] text-slate-400 hover:text-slate-100">Cancel</button>
      </div>
    </form>
  );
}

function Row({ r, busy, onEdit, onRemove, children }: { r: ReqRow; busy: boolean; onEdit?: () => void; onRemove?: () => void; children?: React.ReactNode }) {
  const [how, setHow] = useState(false);
  const Icon = r.passed ? CheckCircle2 : r.passed === false ? XCircle : CircleDashed;
  const name = label(r.requirement), fea = r.requirement.startsWith("load.");      // a finite-element figure is worked out, not measured
  return (
    <li className="border-b border-white/[0.06] py-2.5" data-testid={`req-${r.requirement}`} data-status={r.passed === null ? "unchecked" : r.passed ? "pass" : "fail"}>
      <div className="flex items-start gap-2">
        <Icon size={15} aria-label={r.passed === null ? "Not checked" : r.passed ? "Met" : "Not met"}
          className={clsx("mt-0.5 shrink-0", r.passed ? "text-emerald-400" : r.passed === false ? "text-red-400" : "text-slate-500")} />
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-medium text-slate-200">{name}</div>
          <dl className="mt-0.5 grid grid-cols-[auto_1fr] gap-x-2 text-[12px] leading-snug">
            <dt className="text-slate-500">Wanted</dt><dd className="min-w-0 break-words font-mono text-slate-300">{plain(r.wanted)}</dd>
            <dt className="text-slate-500">{fea ? "Calculated" : "Measured"}</dt>
            <dd className={clsx("min-w-0 break-words font-mono", r.passed ? "text-emerald-300" : r.passed === false ? "text-red-300" : "text-slate-500")}>{r.measured === null ? "not checked yet" : plain(r.measured)}</dd>
          </dl>
          {children}
          <button onClick={() => setHow(!how)} aria-expanded={how} className="mt-0.5 text-[11px] text-slate-500 underline decoration-white/15 underline-offset-2 hover:text-slate-200">{fea ? "How it is calculated" : "How it is measured"}</button>
          {how && <p className="mt-0.5 break-words text-[11px] leading-snug text-slate-400">{r.how}{r.requirement === "load.min_safety_factor" && " “Size it for a load” is stricter: it also counts the most stressed spot at a hole or an edge."}</p>}
        </div>
        {onEdit && <button disabled={busy} onClick={onEdit} aria-label={`Edit: ${name}`} className="-my-0.5 shrink-0 p-1.5 max-md:-my-1 max-md:p-2 text-slate-500 hover:text-slate-100 disabled:opacity-40"><Pencil size={12} /></button>}
        {onRemove && <button disabled={busy} onClick={onRemove} aria-label={`Remove: ${name}`} className="-my-0.5 shrink-0 p-1.5 max-md:-my-1 max-md:p-2 text-slate-500 hover:text-slate-100 disabled:opacity-40"><X size={13} /></button>}
      </div>
    </li>
  );
}

/** "4 of 5 met", or what stands in the way of saying so. */
function headline(c: Pick<ReqCheck, "met" | "total" | "unchecked">) {
  return `${c.met} of ${c.total} met` + (c.unchecked ? `, ${c.unchecked} not checked` : "");
}

/** Keeps the verdict in step with the design, whichever tab is open (the count on the tab needs it). */
export function useRequirementsCheck() {
  const key = useForge((s) => reqKey(s.project));
  const check = useForge((s) => s.checkRequirements);
  useEffect(() => { if (key) check(); }, [key, check]);
}

/** The count on the tab: met of total, only for the version on screen. */
export function ReqBadge() {
  const { reqs, project } = useForge();
  const c = reqs.check;
  if (!c || !c.total || reqs.key !== reqKey(project)) return null;
  const failed = c.met + c.unchecked < c.total;
  return (
    <span id="req-badge" data-testid="req-badge" aria-label={headline(c)} title={headline(c)}
      className={clsx("pointer-events-none absolute right-0 top-0.5 grid h-[13px] place-items-center rounded-full px-[3px] font-mono text-[9px] font-bold leading-none text-on-accent",
        c.passed ? "bg-emerald-400" : failed ? "bg-red-400" : "bg-slate-400")}>{c.met}/{c.total}</span>
  );
}

/** "Meet the requirements": the search's steps as they finish, then the checker's verdict and Keep or Discard. */
function Solve({ current }: { current: ReqCheck }) {
  const { project, solve, agent, busy, reqs, startSolve, endSolve, keepSolve } = useForge();
  const s = solve && project && solve.key.startsWith(`${project.id}|`) ? solve : null;
  const stale = !!s && s.key !== reqKey(project);
  if (!s) {
    if (current.passed || current.error) return null;
    return (
      <div className="mt-3">
        <button disabled={!!busy || reqs.saving || !!reqs.load || !!solve?.running || !!agent?.running} onClick={startSolve} data-testid="solve" className={primary}>Meet the requirements</button>
        <p className="mt-1 text-[11px] leading-snug text-slate-500">Changes dimensions step by step and checks the result. Engineering code, no AI. With a load it runs many finite-element analyses, which can take ten minutes.</p>
      </div>
    );
  }
  const r = s.result;
  const open = r?.verdict.results.filter((x) => !x.passed) ?? [];
  return (
    <section className="mt-3 rounded-lg bg-white/[0.03] p-3 ring-1 ring-white/[0.08]" data-testid="solve-card" aria-label="Meet the requirements">
      <h4 className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-100" role="status" data-testid="solve-verdict">
        {s.running && <Loader2 size={13} className="animate-spin text-accent" />}
        {r ? (r.passed ? "Every requirement is met" : `Can't meet all of them: ${r.verdict.met} of ${r.verdict.total} met`) : s.error ? "Stopped" : <>Working <Elapsed /></>}
      </h4>
      {s.steps.length > 0 && (
        <ol className="mt-2 space-y-2">
          {s.steps.map((x, i) => (
            <li key={i} className="text-[12px] leading-snug text-slate-300" data-testid="solve-step">
              <span className="font-medium">{x.title}</span>{x.detail && <span className="text-slate-500"> ({x.detail})</span>}
              <ChangeChips changes={x.changes} />
            </li>
          ))}
        </ol>
      )}
      {s.running && !r && <p className="mt-2 text-[12px] leading-snug text-slate-500">{s.working}</p>}
      {s.error && <p role="alert" className="mt-2 text-[12px] text-red-300">{s.error}</p>}
      {open.length > 0 && (
        <ul className="mt-2 space-y-1 text-[12px] leading-snug text-red-300" data-testid="solve-open">
          {open.map((x) => <li key={x.requirement}>{label(x.requirement)}: {plain(x.measured ?? "")}, wanted {plain(x.wanted)}</li>)}
        </ul>
      )}
      {r?.why.map((w) => <p key={w} className="mt-2 text-[12px] leading-snug text-slate-300">{w}</p>)}
      {r && !r.changed && <p className="mt-2 text-[12px] text-slate-400">The design was not changed.</p>}
      {stale && <p className="mt-2 text-[12px] text-amber-200/90">The design or the requirements changed after this started, so its result can&apos;t be kept.</p>}
      <div className="mt-2.5 flex items-center gap-2">
        {r?.changed && !stale && <button disabled={!!busy} onClick={keepSolve} data-testid="solve-keep" className={primary}>Keep as a new version</button>}
        <button onClick={endSolve} data-testid="solve-end" className="h-7 px-1.5 text-[12px] text-slate-400 hover:text-slate-100">{s.running ? "Stop" : r?.changed ? "Discard" : "Close"}</button>
      </div>
    </section>
  );
}

/** "Design it for me": the user's own language model designs with FORGE's tools; FORGE checks what it saved. */
function Agent({ current }: { current: ReqCheck }) {
  const { project, agent, solve, busy, reqs, health, userKey, keyProvider, startAgent, endAgent } = useForge();
  const ai = userKey ? activeAi(health, userKey, keyProvider) : null;
  const s = agent && agent.pid === project?.id ? agent : null;
  if (!s) {
    if (current.passed || current.error) return null;
    const claude = !!userKey && keyProvider === "anthropic";
    const ready = !!ai && !claude;
    return (
      <div className="mt-3">
        <button disabled={!ready || !!busy || reqs.saving || !!reqs.load || !!solve?.running || !!agent?.running} onClick={() => ai && startAgent(ai.name)} data-testid="agent-start"
          className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[12px] font-semibold text-slate-100 ring-1 ring-white/15 hover:bg-white/[0.06] disabled:text-slate-500 disabled:hover:bg-transparent">
          <Sparkles size={12} />Design it for me
        </button>
        <p className="mt-1 text-[11px] leading-snug text-slate-500" data-testid="agent-note">
          {ready ? `An AI model designs with FORGE's tools, using your ${ai.name} key and up to about 150,000 tokens of its quota. Your requirements and the current design are sent to that provider. FORGE checks the result.`
            : claude ? "This step uses an AI model and does not work with a Claude key yet. Use a Gemini, Groq or OpenRouter key in Settings, or Meet the requirements, which needs none."
              : "This step uses an AI model and needs your own key (Settings). Meet the requirements needs none."}
        </p>
      </div>
    );
  }
  const r = s.result;
  return (
    <section className="mt-3 rounded-lg bg-white/[0.03] p-3 ring-1 ring-white/[0.08]" data-testid="agent-card" aria-label="Design it for me">
      <p className="flex items-center gap-1 text-[11px] text-slate-400"><Sparkles size={10} />AI model (your key: {s.ai})</p>
      <h4 className="mt-1 flex items-center gap-1.5 text-[13px] font-semibold text-slate-100" role="status" data-testid="agent-status">
        {s.running && <Loader2 size={13} className="animate-spin text-accent" />}
        {r ? `Saved as v${r.version.number}` : s.error ? "No design saved" : <>Designing <Elapsed /></>}
      </h4>
      {s.steps.length > 0 && (
        <ol className="mt-2 space-y-1.5">
          {s.steps.map((x, i) => (
            <li key={i} className="text-[12px] leading-snug" data-testid="agent-step">
              <span className="font-mono text-slate-300">{x.tool}</span> <span className="break-words text-slate-500">{x.args}</span>
              <div className={clsx("break-words", x.kind === "bad" ? "text-red-300" : "text-slate-300")}>{x.text}</div>
            </li>
          ))}
        </ol>
      )}
      {s.running && !r && <p className="mt-2 text-[12px] leading-snug text-slate-500">{s.working}</p>}
      {s.error && <p role="alert" className="mt-2 text-[12px] text-red-300">{s.error}</p>}
      {r && (
        <>
          {r.check && (
            <div className="mt-2.5 border-t border-white/[0.06] pt-2" data-testid="agent-check">
              <p className="text-[12px] font-medium text-slate-200">Checked by FORGE: {headline(r.check)}</p>
              <ul className="mt-1 space-y-0.5 text-[12px] leading-snug">
                {r.check.results.map((x) => <li key={x.requirement} className={x.passed ? "text-emerald-300" : "text-red-300"}>{label(x.requirement)}: {plain(x.measured ?? "not checked")}, wanted {plain(x.wanted)}</li>)}
              </ul>
            </div>
          )}
          {r.check_error && <p className="mt-2 text-[12px] text-amber-200/90">The saved design is not checked yet: {r.check_error}</p>}
          {r.kept_current && <p className="mt-2 text-[12px] text-amber-200/90">You saved another version meanwhile, so that one stays current. Open v{r.version.number} in Design History.</p>}
          {(r.stopped_by || r.error) && <p className="mt-2 text-[12px] text-amber-200/90">{r.error ?? `The model reached ${r.stopped_by} after it saved this design.`}</p>}
          {r.answer && (
            <details className="mt-2 text-[12px] leading-snug text-slate-400">
              <summary className="cursor-pointer text-slate-400 hover:text-slate-100">What the AI model said</summary>
              <p className="mt-1 whitespace-pre-wrap break-words" data-testid="agent-answer">{r.answer}</p>
            </details>
          )}
          {r.unknown_numbers.length > 0 && <p className="mt-1 text-[12px] text-amber-200/90" data-testid="agent-unknown">The model also stated {r.unknown_numbers.join(", ")}, which no FORGE tool returned. Go by FORGE&apos;s check.</p>}
        </>
      )}
      <button onClick={endAgent} data-testid="agent-end" className="mt-2 h-7 px-1.5 text-[12px] text-slate-400 hover:text-slate-100">{s.running ? "Stop" : "Close"}</button>
    </section>
  );
}

const order = (r: ReqRow) => (r.passed === false ? 0 : r.passed === null ? 1 : 2);

/** On a share page: what the owner asked of the part, checked on the shared version. Read-only. */
export function SharedRequirements({ token }: { token: string }) {
  const [c, setC] = useState<SharedCheck | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.sharedRequirements(token).then((r) => live && setC(r), (e) => live && setFailed(e instanceof Error ? e.message : String(e)));
    return () => { live = false; };
  }, [token]);
  return (
    <div className="h-full overflow-y-auto px-3 py-3" data-testid="shared-requirements">
      <div className="mb-1 flex items-center gap-2" aria-live="polite">
        <h3 className="text-[15px] font-semibold text-slate-100" data-testid="req-headline">{c ? (c.error ? "Can't be checked" : headline(c)) : failed ? "Not checked" : "Checking…"}</h3>
        {!c && !failed && <Loader2 size={13} className="animate-spin text-slate-500" />}
        {c && <span className="ml-auto font-mono text-[11px] text-slate-500">v{c.version}</span>}
      </div>
      {(failed || c?.error) && <p role="alert" className="text-[12px] text-red-300">{failed ?? (c!.errors.length ? c!.errors : [c!.error]).join(" ")}</p>}
      {c && c.results.length > 0 && <ul className="border-t border-white/[0.06]">{[...c.results].sort((a, b) => order(a) - order(b)).map((r) => <Row key={r.requirement} r={r} busy={false} />)}</ul>}
      {c && <p className="mt-2 text-[11px] leading-snug text-slate-500">What the designer asked of this part, checked on this version by FORGE&apos;s engineering code, not AI.</p>}
    </div>
  );
}

export default function RequirementsPanel() {
  const { project, build, materials, reqs, busy, checkRequirements, sayRequirements, putRequirements } = useForge();
  const [text, setText] = useState("");
  const [form, setForm] = useState<{ row: string | null; kind: Kind } | null>(null);
  const req = project?.requirements ?? null;
  const key = reqKey(project);
  const c = key && reqs.key === key ? reqs.check : null; // never another version's verdict
  const locked = reqs.saving || !!busy;
  const rows = c ? [...c.results].sort((a, b) => order(a) - order(b)) : [];
  const firstLoad = rows.find((r) => r.requirement.startsWith("load."))?.requirement;

  if (!project || !build) {
    return <div className="px-4 py-6 text-[13px] leading-relaxed text-slate-400">Design a part first. Then say here what it must do, and every version is checked against it.</div>;
  }
  const say = async () => { if (await sayRequirements(text)) setText(""); };
  return (
    <div className="h-full overflow-y-auto px-3 py-3" data-testid="requirements-panel">
      {!req && <p className="mb-2 text-[13px] leading-relaxed text-slate-400">Say what this part must do. Every version is then measured against it.</p>}
      {req && (
        <div className="mb-1 flex items-center gap-2" aria-live="polite">
          <h3 className="text-[15px] font-semibold text-slate-100" data-testid="req-headline">{c ? (c.error ? "Can't be checked" : headline(c)) : reqs.failed ? "Not checked" : "Checking…"}</h3>
          {!c && !reqs.failed && <Loader2 size={13} className="animate-spin text-slate-500" />}
          {c?.version && <span className="ml-auto font-mono text-[11px] text-slate-500">v{c.version.number}</span>}
        </div>
      )}
      {req && !c && reqs.failed && (
        <div role="alert" className="mb-2 text-[12px] text-red-300">{reqs.failed} <button className="underline" onClick={() => checkRequirements()}>Try again</button></div>
      )}
      {c?.error && (
        <div role="alert" className="rounded-md bg-red-500/10 p-2 text-[12px] text-red-200 ring-1 ring-red-500/20">
          {(c.errors.length ? c.errors : [c.error]).join(" ")}
          <button disabled={locked} onClick={() => putRequirements(null)} className="mt-1 block underline">Clear the requirements</button>
        </div>
      )}
      {req && !c && !reqs.failed && <ul className="text-[12px] leading-relaxed text-slate-500">{Object.keys(req).map((k) => <li key={k}>{label(k === "load" ? "load.min_safety_factor" : k)}</li>)}</ul>}
      {rows.length > 0 && (
        <ul className="border-t border-white/[0.06]">
          {rows.map((r) => form?.row === r.requirement ? <li key={r.requirement}><RowForm start={form.kind} req={req!} materials={materials} onDone={() => setForm(null)} /></li> : (
            <Row key={r.requirement} r={r} busy={locked} onRemove={() => putRequirements(without(req!, r.requirement))}
              onEdit={FORM[r.requirement] ? () => setForm({ row: r.requirement, kind: FORM[r.requirement] }) : undefined}>
              {r.passed === null && c?.earlier && (
                <p className="mt-0.5 text-[11px] leading-snug text-slate-500" data-testid="req-earlier">
                  {c.earlier.version ? `v${c.earlier.version}` : "An earlier version"} measured {c.earlier.rows.find((x) => x.requirement === r.requirement)?.measured}. This version has not been checked.
                </p>
              )}
              {r.passed === null && r.requirement === firstLoad && (
                <div className="mt-1.5">
                  <button disabled={!!reqs.load || locked} onClick={() => checkRequirements(true)} data-testid="check-strength" className={primary}>
                    {reqs.load === key ? <><Loader2 size={12} className="animate-spin" />Checking strength <Elapsed /></> : "Check strength (about a minute)"}
                  </button>
                  {reqs.loadError && <p role="alert" className="mt-1 text-[12px] text-red-300">{reqs.loadError}</p>}
                </div>
              )}
            </Row>
          ))}
        </ul>
      )}
      {req && c && <Solve key={project.id} current={c} />}
      {req && c && <Agent key={`agent-${project.id}`} current={c} />}
      {req && !form && c && !c.error && (
        <button disabled={locked} onClick={() => setForm({ row: null, kind: "max_mass_g" })} className="mt-2 flex items-center gap-1 text-[12px] text-slate-400 hover:text-slate-100 disabled:opacity-40"><Plus size={13} />Add requirement</button>
      )}
      {form && form.row === null && <RowForm start={form.kind} req={req ?? {}} materials={materials} onDone={() => setForm(null)} />}

      <form className="mt-3" onSubmit={(e) => { e.preventDefault(); say(); }}>
        <label htmlFor="req-text" className="text-[12px] font-medium text-slate-300">{req ? "Add or change in words" : "What must this part do?"}</label>
        <textarea id="req-text" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder="Hold 8 kg with a safety factor of 2 and weigh under 20 g"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); say(); } }}
          className="mt-1 w-full resize-none rounded-md bg-white/[0.04] px-2 py-1.5 text-[13px] text-slate-100 ring-1 ring-white/10 placeholder:text-slate-600" />
        <div className="mt-1.5 flex items-center gap-2">
          <button type="submit" disabled={locked || !text.trim()} className={primary}>{reqs.saving && <Loader2 size={12} className="animate-spin" />}Save</button>
          {!req && !form && <button type="button" onClick={() => setForm({ row: null, kind: "load" })} className="text-[12px] text-slate-400 hover:text-slate-100">Use a form instead</button>}
        </div>
      </form>
      {reqs.said?.pid === project.id && (reqs.said.unread.length > 0 || reqs.said.notes.length > 0) && (
        <div role="status" className="mt-2 space-y-1 text-[12px] leading-snug" data-testid="req-said">
          {reqs.said.unread.length > 0 && <p className="text-amber-200/90">Not understood as a requirement: {reqs.said.unread.map((u) => `“${u}”`).join(", ")}</p>}
          {reqs.said.notes.map((n) => <p key={n} className="text-slate-400">{n}</p>)}
        </div>
      )}
      {!req && (
        <div className="mt-3 border-t border-white/[0.06]">
          {CHIPS.map((t) => <button key={t} onClick={() => setText(t)} className="block w-full border-b border-white/[0.06] px-1 py-1.5 text-left text-[12px] text-slate-400 hover:bg-white/[0.03] hover:text-slate-100">{t}</button>)}
        </div>
      )}
      <p className="mt-4 text-[11px] leading-snug text-slate-500">
        Sentences are read by rules and checked by FORGE&apos;s CAD kernel and finite-element analysis, not by AI. The strength check is one static load on suggested supports.
      </p>
    </div>
  );
}
