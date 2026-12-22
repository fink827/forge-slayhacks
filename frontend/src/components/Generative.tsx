"use client";
import clsx from "clsx";
import { Activity, AlertTriangle, Box, CheckCircle2, Download, Hexagon, Loader2, Plus, ShieldCheck, Shapes, Square, X } from "lucide-react";
import { genActive, genKey, useForge } from "@/lib/store";
import type { GenIter, GenPhase, GenPrintDir, GenResolution, LoadDir } from "@/lib/types";
import { turbo } from "@/lib/colormap";
import { Elapsed } from "./Assistant";
import SimulatePanel, { SupportsAndLoad } from "./Simulate";

// Whole-run times (optimise + mesh + verify) measured on an idle Apple M1 with the default
// bracket: draft 33 s; fast 81 s carving the part and 92 s growing into the box (71 s for the
// plate); high 176 s to 316 s (docs/evidence/generative). They scale with the part and the
// machine: rough guides only. Draft is the default because it is the one that answers in under
// a minute. "Limit stress" adds one linear solve per iteration in the second half of the run:
// the default bracket's draft run went from 31 s to 37 s (optimise 14 s → 22 s).
const SF_DEFAULT = 4;
const RES: { id: GenResolution; label: string; voxels: string; time: string }[] = [
  { id: "draft", label: "Draft", voxels: "8k voxels", time: "≈ ½ min" },
  { id: "fast", label: "Fast", voxels: "30k voxels", time: "≈ 1½ min" },
  { id: "high", label: "High", voxels: "120k voxels", time: "≈ 3–5 min" },
];
const CASE_DIRS: { label: string; v: LoadDir }[] = [
  { label: "push into face", v: "normal" }, { label: "−Z (down)", v: [0, 0, -1] }, { label: "+Z (up)", v: [0, 0, 1] },
  { label: "+X", v: [1, 0, 0] }, { label: "−X", v: [-1, 0, 0] }, { label: "+Y", v: [0, 1, 0] }, { label: "−Y", v: [0, -1, 0] },
];
const dirKey = (d: LoadDir) => (d === "normal" ? "normal" : d.join(","));
const dirLabel = (d: LoadDir) => CASE_DIRS.find((c) => dirKey(c.v) === dirKey(d))?.label ?? dirKey(d);
const PRINT_DIRS: { v: GenPrintDir; label: string }[] = [
  { v: "+z", label: "building up +Z" }, { v: "-z", label: "building along −Z" },
  { v: "+x", label: "building along +X" }, { v: "-x", label: "building along −X" },
  { v: "+y", label: "building along +Y" }, { v: "-y", label: "building along −Y" },
];
const PHASES: { id: GenPhase; label: string }[] = [
  { id: "voxelise", label: "Voxelising the part" },
  { id: "optimise", label: "Optimising" },
  { id: "reconstruct", label: "Building the mesh" },
  { id: "verify", label: "Verifying with FEA" },
];

function sfTone(sf: number) {
  return sf >= 2 ? "text-emerald-300" : sf >= 1.2 ? "text-amber-300" : "text-red-300";
}
const fmt = (v: number | null | undefined, d = 3) => (v == null ? "—" : Number.isFinite(v) ? v.toPrecision(d) : "∞");

/** Compliance (log scale) and material fraction for every optimiser iteration, drawn as the run
 *  streams in. Dashed lines mark the steps of the projection sharpness β. */
export function GenChart({ iters, target }: { iters: GenIter[]; target?: number }) {
  if (iters.length < 2) return null;
  const W = 260, H = 124, L = 34, R = 26, T = 8, B = 20;
  const cs = iters.map((e) => Math.log10(Math.max(e.compliance, 1e-30)));
  const c0 = Math.min(...cs), c1 = Math.max(...cs);
  const n = Math.max(iters[iters.length - 1].i, 20);
  const x = (i: number) => L + ((i - 1) / (n - 1)) * (W - L - R);
  const yc = (c: number) => T + (1 - (c1 > c0 ? (c - c0) / (c1 - c0) : 0.5)) * (H - T - B);
  const yv = (v: number) => T + (1 - Math.min(Math.max(v, 0), 1)) * (H - T - B);
  const steps = iters.filter((e, k) => k > 0 && e.beta !== iters[k - 1].beta);
  const last = iters[iters.length - 1];
  return (
    <>
    <div className="mt-2 flex justify-between text-[11px]">
      <span className="text-accent-soft">compliance, N·mm (log) — lower is stiffer</span>
      <span className="text-sky-400">material fraction</span>
    </div>
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" data-testid="gen-chart"
         aria-label="Compliance and material fraction for each optimiser iteration">
      <line x1={L} y1={H - B} x2={W - R} y2={H - B} stroke="rgba(255,255,255,.12)" />
      <line x1={L} y1={T} x2={L} y2={H - B} stroke="rgba(255,255,255,.12)" />
      <line x1={W - R} y1={T} x2={W - R} y2={H - B} stroke="rgba(255,255,255,.06)" />
      {steps.map((e) => (
        <g key={e.i}>
          <line x1={x(e.i)} y1={T} x2={x(e.i)} y2={H - B} stroke="rgba(148,163,184,.25)" strokeDasharray="2 3" />
          <text x={x(e.i) + 2} y={T + 7} fontSize={7} fill="#979389">β {e.beta}</text>
        </g>
      ))}
      {target != null && <line x1={L} y1={yv(target)} x2={W - R} y2={yv(target)} stroke="#38bdf8" strokeOpacity={0.35} strokeDasharray="3 3" />}
      <polyline points={iters.map((e) => `${x(e.i).toFixed(1)},${yv(e.volume_fraction).toFixed(1)}`).join(" ")} fill="none" stroke="#38bdf8" strokeOpacity={0.8} />
      <polyline points={iters.map((e, k) => `${x(e.i).toFixed(1)},${yc(cs[k]).toFixed(1)}`).join(" ")} fill="none" stroke="#f58049" strokeWidth={1.4} />
      <circle cx={x(last.i)} cy={yc(cs[cs.length - 1])} r={2.4} fill="#f58049" />
      <text x={L - 3} y={T + 6} textAnchor="end" fontSize={8} fill="#f58049">{fmt(10 ** c1, 2)}</text>
      <text x={L - 3} y={H - B} textAnchor="end" fontSize={8} fill="#f58049">{fmt(10 ** c0, 2)}</text>
      <text x={W - R + 3} y={T + 6} fontSize={8} fill="#38bdf8">1</text>
      <text x={W - R + 3} y={H - B} fontSize={8} fill="#38bdf8">0</text>
      <text x={L} y={H - 6} fontSize={8} fill="#979389">1</text>
      <text x={W - R} y={H - 6} textAnchor="end" fontSize={8} fill="#979389">{n}</text>
      <text x={(L + W - R) / 2} y={H - 6} textAnchor="middle" fontSize={8} fill="#88847d">iteration</text>
    </svg>
    </>
  );
}

/** Colour legend over the viewport while the verification stress map is shown. */
export function GenLegend() {
  const { gen, build } = useForge();
  const active = useForge(genActive);
  const r = gen.result;
  if (!r || !gen.stress || gen.show === "original" || !active || gen.hash !== build?.spec_hash || !r.verification.surface) return null;
  const max = r.verification.results.p99_von_mises_mpa;
  const stops = Array.from({ length: 11 }, (_, i) => {
    const [cr, cg, cb] = turbo(i / 10);
    return `rgb(${Math.round(cr * 255)},${Math.round(cg * 255)},${Math.round(cb * 255)}) ${i * 10}%`;
  }).join(",");
  return (
    <div className="pointer-events-auto absolute bottom-14 left-14 w-60 rounded-lg sm:left-3 bg-raised p-2.5 text-[11px] text-slate-300 shadow-xl ring-1 ring-white/10">
      <div className="mb-1.5 font-semibold text-slate-300">von Mises stress · verification FEA</div>
      <div className="h-2 w-full rounded-full" style={{ background: `linear-gradient(90deg,${stops})` }} />
      <div className="mt-1 flex justify-between font-mono"><span>0</span><span>{(max / 2).toPrecision(3)}</span><span>≥ {max.toPrecision(3)} MPa</span></div>
      <div className="mt-1 text-[11px] leading-snug text-slate-500">Scale saturates at the 99th percentile; peak {r.verification.results.max_von_mises_mpa.toPrecision(3)} MPa.</div>
    </div>
  );
}

function Stat({ label, value, unit, sub, tone, testid, title }: { label: string; value: string; unit?: string; sub?: string; tone?: string; testid?: string; title?: string }) {
  return (
    <div className="border-t border-white/[0.09] pb-1 pt-2">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className={clsx("font-mono text-[18px] font-semibold", tone ?? "text-slate-100")} data-testid={testid}>
        {value}{unit && <span className="ml-1 text-[12px] text-slate-500">{unit}</span>}
      </div>
      {sub && <div className="text-[11px] text-slate-500" title={title}>{sub}</div>}
    </div>
  );
}

/** The Strength tab: analyse the part as it is, or generate a lighter one for the same supports and load. */
export function StructuralTab() {
  const { gen, setGen } = useForge();
  const tab = (on: boolean) => clsx("flex flex-1 items-center justify-center gap-1.5 rounded-md py-1 text-[12px] font-medium transition",
    on ? "bg-white/[0.08] text-slate-100" : "text-slate-500 hover:text-slate-300");
  return (
    <div className="flex h-full flex-col">
      <div className="mx-3 mt-2.5 flex shrink-0 gap-0.5 rounded-lg bg-white/[0.03] p-0.5 ring-1 ring-white/[0.06]">
        <button onClick={() => setGen({ open: false })} data-testid="fea-mode-analyse" className={tab(!gen.open)}><Activity size={12} />Analyse</button>
        <button onClick={() => setGen({ open: true })} data-testid="fea-mode-generate" className={tab(gen.open)}><Shapes size={12} />Generative design</button>
      </div>
      <div className="min-h-0 flex-1">{gen.open ? <GenerativePanel /> : <SimulatePanel />}</div>
    </div>
  );
}

export default function GenerativePanel() {
  const { build, sim, gen, setGen, runGenerative, cancelGenerative, downloadGenerative, health } = useForge();
  if (!build) return <div className="p-4 text-[13px] text-slate-500">No design yet.</div>;
  if (health && health.generative === false) {
    return <div className="p-4 text-[13px] text-slate-400">Generative design isn&apos;t available on this server (it needs the gmsh mesher, which has no build for its platform).</div>;
  }
  const compName = sim.component ?? build.components[0]?.name;
  const comp = build.analysis.components.find((c) => c.name === compName) ?? build.analysis.components[0];
  const mass0 = comp?.mass_g ?? 0;
  const mine = gen.hash === build.spec_hash;
  const r = mine ? gen.result : null;
  const stale = !!gen.result && !mine;
  const running = gen.running && mine;
  const ready = sim.fixtures.length > 0 && sim.load.faces.length > 0 && sim.load.force_n !== 0;
  const v = r?.verification;
  const chip = (on: boolean) => clsx("rounded-md px-2 py-1 text-[12px] ring-1 transition",
    on ? "bg-white/[0.08] text-slate-100 ring-white/20" : "text-slate-500 ring-white/[0.06] hover:text-slate-300");

  return (
    <div className="h-full overflow-y-auto px-3 py-3 text-[13px]" data-testid="gen-panel">
      <p className="mb-3 text-[12px] leading-snug text-slate-400">
        Topology optimisation: pick what is bolted down and what carries the load, set a mass target, and a
        stiffness optimiser (SIMP, on a voxel grid) carves the part down to it. The result is turned into a
        watertight mesh and then checked by FORGE&apos;s separate finite-element solver.
        {build.components.length > 1 && <> Working on <span className="text-slate-200">{compName}</span>.</>}
      </p>

      <SupportsAndLoad sliding={false} />
      {sim.sliders.length > 0 && (
        <div className="mt-1.5 text-[11px] leading-snug text-amber-300/90" data-testid="gen-sliders-note">
          Generative design uses fixed faces only: the {sim.sliders.length} sliding support{sim.sliders.length === 1 ? " is" : "s are"} left out here.
        </div>
      )}

      <div className="mt-2" data-testid="gen-cases">
        {gen.extraCases.map((c, k) => (
          <div key={k} className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-500">
            <span className="w-16 shrink-0">Also, alone:</span>
            <input type="number" value={c.force_n} min={0} step={10} disabled={running} aria-label={`Load case ${k + 2} force in newtons`}
              onChange={(e) => setGen({ extraCases: gen.extraCases.map((x, i) => (i === k ? { ...x, force_n: Number(e.target.value) } : x)) })}
              className="w-16 rounded-md bg-white/[0.04] px-1.5 py-1 font-mono text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft" />
            <span>N</span>
            <select value={dirKey(c.direction)} disabled={running} aria-label={`Load case ${k + 2} direction`}
              onChange={(e) => setGen({ extraCases: gen.extraCases.map((x, i) => (i === k ? { ...x, direction: CASE_DIRS.find((d) => dirKey(d.v) === e.target.value)!.v } : x)) })}
              className="flex-1 rounded-md bg-white/[0.04] px-1.5 py-1 text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
              {CASE_DIRS.map((d) => <option key={dirKey(d.v)} value={dirKey(d.v)}>{d.label}</option>)}
            </select>
            <button disabled={running} onClick={() => setGen({ extraCases: gen.extraCases.filter((_, i) => i !== k) })}
              aria-label={`Remove load case ${k + 2}`} className="hit text-slate-500 hover:text-slate-200"><X size={12} /></button>
          </div>
        ))}
        {gen.extraCases.length < 3 && (
          <button disabled={running} data-testid="gen-add-case"
            onClick={() => setGen({ extraCases: [...gen.extraCases, { force_n: Math.max(1, Math.round(sim.load.force_n / 2)), direction: [0, 1, 0] }] })}
            title="A second load on the same faces that the part must also carry, on its own (for example a sideways knock). The optimiser designs for all cases together and each is verified."
            className="mt-1 flex items-center gap-1 text-[12px] text-slate-400 hover:text-slate-200 disabled:opacity-40">
            <Plus size={11} />Add a load case
          </button>
        )}
      </div>

      <h4 className="mb-1.5 mt-4 text-[12px] font-semibold text-slate-300">2 · Target</h4>
      <label className="block text-[11px] text-slate-500">
        <div className="flex items-baseline justify-between">
          <span>Mass target</span>
          <span className="font-mono text-[13px] text-slate-100" data-testid="gen-target-label">
            {(mass0 * gen.targetPct / 100).toFixed(1)} g <span className="text-slate-500">· {gen.targetPct} % of {mass0.toFixed(1)} g</span>
          </span>
        </div>
        <input type="range" min={20} max={95} step={5} value={gen.targetPct} disabled={running} data-testid="gen-target"
          onChange={(e) => setGen({ targetPct: Number(e.target.value) })} className="mt-1 w-full accent-accent" />
      </label>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2">
        <label className="flex flex-col gap-1 text-[11px] text-slate-500" title="Sets the optimiser's filter radius: members thinner than about this can't form. At least 0.8 mm (two 0.4 mm nozzle lines). The thinnest wall of the result is measured and reported.">
          Min. member (mm)
          <input type="number" min={0.8} max={50} step={0.2} value={gen.minMember} disabled={running} data-testid="gen-min-member"
            onChange={(e) => setGen({ minMember: Math.max(0.8, Number(e.target.value) || 0.8) })}
            className="rounded-md bg-white/[0.04] px-2 py-1.5 font-mono text-[13px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus:ring-accent/50" />
        </label>
        <div className="flex flex-col gap-1 text-[11px] text-slate-500">Design space
          <div className="flex gap-1">
            <button disabled={running} onClick={() => setGen({ domain: "part" })} className={clsx(chip(gen.domain === "part"), "flex flex-1 items-center justify-center gap-1")}
              data-testid="gen-domain-part" title="Material can only be removed from the part as it is."><Hexagon size={11} />Part</button>
            <button disabled={running} onClick={() => setGen({ domain: "bbox" })} className={clsx(chip(gen.domain === "bbox"), "flex flex-1 items-center justify-center gap-1")}
              data-testid="gen-domain-bbox" title="Material may also grow anywhere inside the part's bounding box, except through bolt holes."><Box size={11} />Box</button>
          </div>
        </div>
      </div>
      <div className="mt-1 text-[11px] leading-snug text-slate-500">
        {gen.domain === "part" ? "Part: the optimiser only removes material from the part as it is."
          : "Box: material may also grow anywhere in the part's bounding box (bolt holes and a bolt-head column stay clear)."}
      </div>
      <label className="mt-2 flex items-center gap-2 text-[11px] text-slate-500"
        title="Adds the 45° overhang rule to the optimisation: every voxel must rest on material in the layer below, so the part prints along this direction without supports. The material kept around supports, loads and holes is exempt.">
        Print without supports
        <select value={gen.printDir ?? ""} disabled={running} data-testid="gen-print-dir"
          onChange={(e) => setGen({ printDir: (e.target.value || null) as GenPrintDir | null })}
          className="rounded-md bg-white/[0.04] px-2 py-1 text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
          <option value="">off</option>
          {PRINT_DIRS.map((d) => <option key={d.v} value={d.v}>{d.label}</option>)}
        </select>
      </label>
      <label className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-500"
        title="If the part, its supports and its load are mirror images across a plane through the part's centre, only half is optimised: about twice as fast, and the result is exactly symmetric. An asymmetric request is refused with the reason.">
        Mirror symmetry
        <select value={gen.symmetry ?? ""} disabled={running} data-testid="gen-symmetry"
          onChange={(e) => setGen({ symmetry: (e.target.value || null) as "x" | "y" | "z" | null })}
          className="rounded-md bg-white/[0.04] px-2 py-1 text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
          <option value="">off</option>
          <option value="x">across X (left / right)</option>
          <option value="y">across Y (front / back)</option>
          <option value="z">across Z (top / bottom)</option>
        </select>
      </label>
      <label className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-500"
        title="Besides maximising stiffness, the optimiser holds down the 99th-percentile von Mises stress of its voxel model (a smooth p-norm aggregate), aiming for this safety factor against the material's strength. An approximation, not a guarantee: the verified safety factor in the result says whether it was reached. Removing material raises the percentile by itself, so a high target can be out of reach at a low mass target.">
        <input type="checkbox" checked={gen.targetSf != null} disabled={running} data-testid="gen-limit-stress"
          onChange={(e) => setGen({ targetSf: e.target.checked ? SF_DEFAULT : null })} />
        Limit stress: safety factor ≥
        <input type="number" min={1} max={50} step={0.5} value={gen.targetSf ?? SF_DEFAULT} disabled={running || gen.targetSf == null}
          data-testid="gen-target-sf" aria-label="Safety factor to aim for"
          onChange={(e) => setGen({ targetSf: Math.min(50, Math.max(1, Number(e.target.value) || 1)) })}
          className="w-14 rounded-md bg-white/[0.04] px-1.5 py-1 font-mono text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft disabled:opacity-40" />
      </label>
      {gen.targetSf != null && (
        <div className="mt-1 text-[11px] leading-snug text-slate-500" data-testid="gen-limit-stress-note">
          Approximate (a p-norm of the voxel stresses, 99th percentile); peak stress at sharp corners is not limited.
          The result says whether the verified safety factor reached it. Adds about half to the optimising time.
        </div>
      )}
      <div className="mt-2 flex items-center gap-1.5">
        <span className="text-[11px] text-slate-500">Resolution</span>
        {RES.map((o) => {
          // a slower server states its own measured times, and leaves out what can't finish there
          const host = health?.host;
          const offered = !host || host.generative_resolutions.includes(o.id);
          const time = host?.generative_times[o.id] ?? o.time;
          const where = host?.times_measured_on ?? "an Apple M1";
          return (
            <button key={o.id} aria-pressed={gen.resolution === o.id} disabled={running || !offered} onClick={() => setGen({ resolution: o.id })} data-testid={`gen-res-${o.id}`}
              title={offered ? `${o.voxels}, ${time} on ${where}`
                : `${o.voxels}: takes longer than this server's limit. The desktop app runs it on your own computer.`}
              className={clsx(chip(gen.resolution === o.id), !offered && "cursor-not-allowed opacity-40")}>
              {o.label} <span className="text-[11px] text-slate-500">{offered ? time : "desktop app"}</span>
            </button>
          );
        })}
      </div>

      {running ? (
        <button onClick={cancelGenerative} data-testid="gen-cancel"
          className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg bg-white/[0.06] py-2 text-[13px] font-semibold text-slate-100 ring-1 ring-white/10 transition hover:bg-white/[0.1]">
          <Square size={13} />Cancel
        </button>
      ) : (
        <button disabled={!ready} onClick={runGenerative} data-testid="gen-run"
          className="mt-3 flex w-full items-center justify-center gap-2 rounded-md bg-accent py-2 text-[13px] font-semibold text-on-accent transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-white/[0.07] disabled:text-slate-500">
          <Shapes size={14} />Generate
        </button>
      )}
      {!ready && !running && <div className="mt-1.5 text-center text-[11px] text-slate-500">Pick at least one fixed face and a loaded face with a force, or press Suggest.</div>}
      {gen.error && mine && <div role="alert" className="mt-2 rounded-md bg-red-500/10 p-2 text-[12px] text-red-200 ring-1 ring-red-500/20" data-testid="gen-error">{gen.error}</div>}
      {stale && <div className="mt-2 rounded-md bg-amber-500/10 p-2 text-[12px] text-amber-200 ring-1 ring-amber-500/20">The design changed since this result — generate again.</div>}
      {r && !running && gen.resultKey !== genKey(sim, gen) && (
        <div className="mt-2 rounded-md bg-amber-500/10 p-2 text-[12px] text-amber-200 ring-1 ring-amber-500/20" data-testid="gen-outdated">
          The supports, load or targets changed since the result below — generate again to update it.
        </div>
      )}

      {running && (
        <div role="status" className="mt-3 rounded-lg bg-white/[0.02] p-2.5 ring-1 ring-white/[0.06]" data-testid="gen-live">
          <div className="flex items-center gap-2 text-[12px] text-slate-200">
            <Loader2 size={13} className="animate-spin text-accent-soft" />
            <span data-testid="gen-phase">{PHASES.find((p) => p.id === gen.phase)?.label ?? "Starting"}</span>
            {gen.phase === "optimise" && gen.iters.length > 0 && <span className="font-mono text-slate-500" data-testid="gen-iter">iteration {gen.iters[gen.iters.length - 1].i}</span>}
            <span className="ml-auto"><Elapsed /></span>
          </div>
          <div className="mt-1.5 flex gap-1">
            {PHASES.map((p, k) => {
              const at = PHASES.findIndex((q) => q.id === gen.phase);
              return <div key={p.id} title={p.label} className={clsx("h-1 flex-1 rounded-full", k < at ? "bg-accent" : k === at ? "animate-pulse bg-accent-hover" : "bg-white/[0.08]")} />;
            })}
          </div>
          {gen.problem && (
            <div className="mt-1.5 font-mono text-[11px] leading-relaxed text-slate-500">
              {gen.problem.voxels.toLocaleString()} voxels of {gen.problem.voxel_mm.toFixed(2)} mm · grid {gen.problem.shape.join("×")}
              {gen.problem.symmetry ? ` · solving half (mirror across ${gen.problem.symmetry.toUpperCase()})` : ""} ·
              {" "}{(100 * gen.problem.keep_fraction).toFixed(0)} % kept around supports, loads and holes
            </div>
          )}
          <GenChart iters={gen.iters} target={gen.problem?.volume_fraction} />
        </div>
      )}

      {r && v && (
        <div className="mt-4" data-testid="gen-result">
          <h4 className="mb-1.5 text-[12px] font-semibold text-slate-300">3 · Result</h4>
          <div className="mb-1.5 flex gap-1.5 rounded-md bg-sky-500/10 px-2 py-1.5 text-[12px] leading-snug text-sky-100 ring-1 ring-sky-500/20" data-testid="gen-notice">
            <Hexagon size={12} className="mt-0.5 shrink-0" />
            <span>Generated mesh, not B-rep, no parameters: STL and 3MF carry the mesh, STEP is a faceted solid made from it
              (planar faces, not smooth NURBS). Faces shared with the original part
              {r.checks.exact_holes > 0 ? ` and its ${r.checks.exact_holes} round bore${r.checks.exact_holes === 1 ? "" : "s"}` : ""} are exact;
              new surfaces follow the {r.problem.voxel_mm.toFixed(2)} mm voxels to about half a voxel.</span>
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2">
            <Stat label="Mass" value={`${r.mass.generated_g.toFixed(1)}`} unit="g" testid="gen-mass"
              sub={`was ${r.mass.original_g.toFixed(1)} g`} />
            <Stat label="Mass saved" value={`${r.mass.saved_pct.toFixed(1)}`} unit="%" tone="text-emerald-300" testid="gen-mass-saved"
              sub={`target ${r.mass.target_g.toFixed(1)} g`} />
            <Stat label="Safety factor · verified" value={fmt(v.results.safety_factor_p99)} tone={sfTone(v.results.safety_factor_p99)} testid="gen-sf"
              title={v.original.quality ? `The original part's figures are from FORGE's ${v.original.quality} FEA mesh. A strength answer in the chat uses the fine mesh, so it can differ by a few per cent.` : undefined}
              sub={`original ${fmt(v.original.safety_factor_p99)}${v.original.quality ? ` (${v.original.quality} mesh)` : ""} · ${v.stress_check ? (v.stress_check.ok ? `meets target ${v.stress_check.target_sf}` : `below target ${v.stress_check.target_sf}`) : `peak ${fmt(v.results.safety_factor)}`}`} />
            <Stat label="von Mises (p99)" value={fmt(v.results.p99_von_mises_mpa)} unit="MPa"
              sub={`original ${fmt(v.original.p99_von_mises_mpa)} MPa`} />
            <Stat label="Max deflection" value={fmt(v.results.max_displacement_mm)} unit="mm"
              sub={`original ${fmt(v.original.max_displacement_mm)} mm`} />
            <Stat label="Stiffness vs original" value={v.comparison.stiffness_ratio == null ? "—" : `×${fmt(v.comparison.stiffness_ratio)}`}
              tone={(v.comparison.stiffness_ratio ?? 0) >= 1 ? "text-emerald-300" : "text-slate-100"} testid="gen-stiffness"
              sub="same load, max deflection" />
          </div>
          {r.stress_limit && (
            <div className={clsx("mt-1.5 flex gap-1.5 rounded-md px-2 py-1.5 text-[12px] leading-snug ring-1",
              r.stress_limit.reached ? "bg-emerald-500/10 text-emerald-200 ring-emerald-500/20" : "bg-amber-500/10 text-amber-200 ring-amber-500/20")}
              data-testid="gen-stress-limit" data-reached={r.stress_limit.reached}>
              {r.stress_limit.reached ? <CheckCircle2 size={13} className="mt-0.5 shrink-0" /> : <AlertTriangle size={13} className="mt-0.5 shrink-0" />}
              <span>
                Stress limit: aimed for safety factor ≥ {r.stress_limit.target_sf} (p99 stress ≤ {fmt(r.stress_limit.limit_mpa)} MPa).
                {" "}Verified: {fmt(r.stress_limit.verified_sf)}, {r.stress_limit.reached ? "reached" : "not reached at this mass target"}.
                {" "}The optimiser&apos;s own voxel model says {fmt(r.stress_limit.optimiser_sf)}.
              </span>
            </div>
          )}
          {v.cases && v.cases.length > 1 && (
            <table className="mt-1.5 w-full font-mono text-[11px] text-slate-400" data-testid="gen-case-table">
              <thead><tr className="text-[11px] text-slate-500"><td>load case</td><td className="text-right">SF</td><td className="text-right">was</td><td className="text-right">defl. mm</td><td className="text-right">was</td></tr></thead>
              <tbody>
                {v.cases.map((c) => {
                  const what = c.case === 0 ? `${sim.load.force_n} N ${dirLabel(sim.load.direction)}`
                    : gen.extraCases[c.case - 1] ? `${gen.extraCases[c.case - 1].force_n} N ${dirLabel(gen.extraCases[c.case - 1].direction)}` : `case ${c.case + 1}`;
                  return (
                    <tr key={c.case} className={c.case === v.worst_case ? "text-slate-100" : ""}>
                      <td>{what}{c.case === v.worst_case ? " · governs" : ""}</td>
                      <td className="text-right">{fmt(c.results.safety_factor_p99)}</td><td className="text-right text-slate-500">{fmt(c.original.safety_factor_p99)}</td>
                      <td className="text-right">{fmt(c.results.max_displacement_mm)}</td><td className="text-right text-slate-500">{fmt(c.original.max_displacement_mm)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <div className={clsx("mt-1.5 flex gap-1.5 rounded-md px-2 py-1.5 text-[12px] leading-snug ring-1",
            v.method === "p2-tet" ? "bg-emerald-500/10 text-emerald-200 ring-emerald-500/20" : "bg-amber-500/10 text-amber-200 ring-amber-500/20")} data-testid="gen-verified">
            {v.method === "p2-tet" ? <ShieldCheck size={13} className="mt-0.5 shrink-0" /> : <AlertTriangle size={13} className="mt-0.5 shrink-0" />}
            <span>
              {v.method === "p2-tet"
                ? <>Checked by a different solver than the one that designed it: {v.mesh.elements.toLocaleString()} {v.mesh.element}s on a new gmsh mesh of this shape ({v.mesh.dofs.toLocaleString()} dofs).</>
                : <>{v.label}. {v.notes[0]}</>}
              {" "}The optimiser&apos;s own voxel model predicted {fmt(r.prediction.max_displacement_mm[0])} mm.
            </span>
          </div>

          <div className="mt-2 flex items-center gap-1.5">
            <span className="text-[11px] text-slate-500">Show</span>
            {(["original", "both", "generated"] as const).map((m) => (
              <button key={m} aria-pressed={gen.show === m} onClick={() => setGen({ show: m })} data-testid={`gen-view-${m}`} className={chip(gen.show === m)}>
                {m === "both" ? "before + after" : m}
              </button>
            ))}
            {v.surface && (
              <label className="ml-auto flex items-center gap-1.5 text-[12px] text-slate-400">
                <input type="checkbox" checked={gen.stress} data-testid="gen-stress" onChange={(e) => setGen({ stress: e.target.checked })} />stress
              </label>
            )}
          </div>

          <div className="mt-2.5 flex gap-1.5">
            {(["stl", "3mf", "step"] as const).map((f) => (
              <button key={f} disabled={!!gen.exporting} onClick={() => downloadGenerative(f)} data-testid={`gen-download-${f}`}
                title={f === "step" ? "A faceted solid for CAD: planar faces approximating the generated surface, not smooth NURBS. Takes about 10–30 s to build and check."
                  : "The generated triangle mesh, for slicers and printing"}
                className="flex flex-1 items-center justify-center gap-1.5 rounded-md bg-white/[0.06] px-2 py-1.5 text-[12px] font-medium text-slate-100 ring-1 ring-white/10 hover:bg-white/[0.1] disabled:opacity-40">
                {gen.exporting === f ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />}{f.toUpperCase()}
              </button>
            ))}
          </div>
          {gen.exportNote && (
            <div role={gen.exportNote.ok ? "status" : "alert"} className={clsx("mt-1.5 rounded-md px-2 py-1.5 text-[11px] leading-snug", gen.exportNote.ok ? "bg-emerald-500/10 text-emerald-300" : "bg-red-500/10 text-red-300")} data-testid="gen-export-note">
              {gen.exportNote.text}
            </div>
          )}

          <div className="mt-2.5 font-mono text-[11px] leading-relaxed text-slate-500" data-testid="gen-checks">
            <CheckCircle2 size={10} className="mr-1 inline text-emerald-400" />
            watertight · {r.checks.shells} shell · {r.mesh.triangle_count.toLocaleString()} triangles ·{r.checks.self_intersections === 0 ? " no self-intersections ·" : ""} volume {r.checks.volume_error_pct >= 0 ? "+" : ""}{r.checks.volume_error_pct.toFixed(2)} % vs voxels ·
            {r.checks.thin_walls
              ? (r.checks.thin_walls.triangles === 0
                ? ` no wall under ${r.checks.thin_walls.limit_mm} mm (every triangle measured) ·`
                : ` walls under ${r.checks.thin_walls.limit_mm} mm: ${r.checks.thin_walls.area_mm2 < 10 ? r.checks.thin_walls.area_mm2.toFixed(1) : r.checks.thin_walls.area_mm2.toFixed(0)} mm², thinnest ${r.checks.thin_walls.min_mm?.toFixed((r.checks.thin_walls.min_mm ?? 1) < 0.095 ? 3 : 2)} mm (every triangle measured) ·`)
              : ` thinnest wall ${r.checks.min_wall_mm == null ? "—" : `${r.checks.min_wall_mm.toFixed(2)} mm`} (ray cast) ·`}
            {r.checks.sheet_samples ? ` ${r.checks.sheet_samples.toLocaleString()} thin spots given their voxels' thickness ·` : ""}
            {r.checks.outside_part_mm != null && (r.checks.outside_part_mm < 0.0005
              ? " within the original part (exact distance) ·"
              : ` ${r.checks.outside_part_mm.toFixed(3)} mm outside the original part ·`)}
            {" "}{r.optimisation.iterations} iterations on {r.problem.voxels.toLocaleString()} voxels{r.optimisation.converged ? " (converged)" : r.optimisation.settle?.settled ? " (iteration cap; settled)" : " (iteration cap)"} ·
            {" "}{r.timing_s.optimise?.toFixed(0)} s optimise + {r.timing_s.reconstruct?.toFixed(0)} s mesh + {r.timing_s.verify?.toFixed(0)} s verify
          </div>
          {r.overhang && (
            <div className={clsx("mt-1.5 rounded-md px-2 py-1.5 text-[12px] leading-snug ring-1",
              r.overhang.unsupported_voxels === 0 ? "bg-emerald-500/10 text-emerald-200 ring-emerald-500/20" : "bg-amber-500/10 text-amber-200 ring-amber-500/20")} data-testid="gen-overhang">
              Print direction {r.overhang.direction}: {r.overhang.unsupported_voxels} of {r.overhang.solid_voxels.toLocaleString()} solid voxels
              lack material below them. On the mesh, {r.overhang.overhang_area_mm2.toFixed(0)} mm²
              ({(100 * r.overhang.overhang_area_mm2 / r.overhang.surface_area_mm2).toFixed(1)} % of the surface) faces down
              within {r.overhang.limit_deg}° of horizontal; bed contact {r.overhang.plate_contact_mm2.toFixed(0)} mm².
            </div>
          )}
          <GenChart iters={r.optimisation.history} target={r.problem.volume_fraction} />
          {(r.notes.length > 0 || v.notes.length > 0) && (
            <ul className="mt-2 space-y-1 text-[12px] leading-snug text-slate-400" data-testid="gen-notes">
              {[...r.notes, ...v.notes.filter((n) => !n.startsWith("Linear-static"))].map((n) => <li key={n} className="flex gap-1.5"><span className="text-slate-600">•</span>{n}</li>)}
            </ul>
          )}
          <details className="mt-2 text-[12px] text-slate-500">
            <summary className="cursor-pointer text-slate-400 hover:text-slate-200">What this does not cover</summary>
            <ul className="mt-1 space-y-1 leading-snug">{r.limits.map((n) => <li key={n} className="flex gap-1.5"><span className="text-slate-600">•</span>{n}</li>)}</ul>
          </details>
        </div>
      )}
      <p className="mt-4 text-[11px] leading-snug text-slate-500">
        A deterministic optimiser and solver, not a certification: linear elasticity, small deflections, ideal supports,
        stiffness-driven. Stress is only constrained with &quot;Limit stress&quot; on, and then approximately
        (a percentile of the voxel model, not the peak). Validate safety-critical parts by test.
      </p>
    </div>
  );
}
