"use client";
import clsx from "clsx";
import { useState } from "react";
import { Anchor, ArrowDownToLine, AudioWaveform, Feather, Grid3x3, Lightbulb, Loader2, MousePointerClick, MoveHorizontal, Play, Plus, X } from "lucide-react";
import { feaView, genActive, governingCase, simCases, useForge } from "@/lib/store";
import type { LoadDir, OptimizeEval } from "@/lib/types";
import { turbo } from "@/lib/colormap";
import { inSentence } from "@/lib/format";
import { Elapsed } from "./Assistant";
import { AskCard } from "./AskCard";
import { FacePicker } from "./FacePicker";

const DIRS: { label: string; v: LoadDir }[] = [
  { label: "Push into face", v: "normal" },
  { label: "−Z (down)", v: [0, 0, -1] }, { label: "+Z (up)", v: [0, 0, 1] },
  { label: "+X", v: [1, 0, 0] }, { label: "−X", v: [-1, 0, 0] },
  { label: "+Y", v: [0, 1, 0] }, { label: "−Y", v: [0, -1, 0] },
];
const SIZABLE = ["bracket", "mounting_plate", "bearing_housing", "enclosure", "custom"];
const SIZABLE_LABEL: Record<string, string> = { bracket: "thickness", mounting_plate: "thickness", bearing_housing: "wall",
                                                enclosure: "wall", custom: "height" };
const dirKey = (d: LoadDir) => (d === "normal" ? "normal" : d.join(","));

function sfTone(sf: number) {
  return sf >= 2 ? "text-emerald-300" : sf >= 1.2 ? "text-amber-300" : "text-red-300";
}

function Gradient() {
  const stops = Array.from({ length: 11 }, (_, i) => {
    const [r, g, b] = turbo(i / 10);
    return `rgb(${Math.round(r * 255)},${Math.round(g * 255)},${Math.round(b * 255)}) ${i * 10}%`;
  }).join(",");
  return <div className="h-2 w-full rounded-full" style={{ background: `linear-gradient(90deg,${stops})` }} />;
}

/** The vibration legend. On a phone-width screen it is one line until opened, so it does not cover the part. */
function ModalLegend({ box, index, hz }: { box: string; index: number; hz: number }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={box} data-testid="modal-legend">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-slate-300">Mode {index} · {fmtHz(hz)}</span>
        <button onClick={() => setOpen(!open)} aria-expanded={open} data-testid="modal-legend-toggle"
          className="hit text-[11px] text-slate-400 hover:text-slate-200 sm:hidden">{open ? "Hide key" : "Show key"}</button>
      </div>
      <div className={open ? "" : "hidden sm:block"} data-testid="modal-legend-body">
        <div className="mt-1.5"><Gradient /></div>
        <div className="mt-1 flex justify-between font-mono"><span>still</span><span>moves most</span></div>
        <div className="mt-1 text-[11px] leading-snug text-slate-500">The shape of the vibration, exaggerated. A mode has no amplitude of its own.</div>
      </div>
    </div>
  );
}

/** Colour legend overlaid on the viewport while FEA results are shown. */
export function FeaLegend() {
  const { sim, build } = useForge();
  const inGenerate = useForge(genActive);
  if (inGenerate || !sim.show || !build) return null;
  const box = "pointer-events-auto absolute bottom-14 left-14 w-60 rounded-lg sm:left-3 bg-raised p-2.5 text-[11px] text-slate-300 shadow-xl ring-1 ring-white/10";
  if (sim.kind === "modal") {
    const m = sim.modal.result && sim.modal.hash === build.spec_hash ? sim.modal.result.modes[sim.modal.selected] : null;
    if (!m) return null;
    return <ModalLegend box={box} index={m.index} hz={m.frequency_hz} />;
  }
  const v = feaView(sim);
  if (!v || sim.resultHash !== build.spec_hash) return null;
  const r = sim.result!;
  const stress = sim.field === "stress";
  const max = stress ? v.p99 : v.max_disp;
  const unit = stress ? "MPa" : "mm";
  return (
    <div className={box} data-testid="fea-legend">
      <div className="mb-1.5 flex items-center justify-between">
        <span className="font-semibold text-slate-300">{stress ? "von Mises stress" : "Displacement"}</span>
        <span className="text-slate-500">{v.envelope ? "undeformed" : `×${(v.deform_scale * sim.deform).toFixed(0)} deform`}</span>
      </div>
      {v.label && <div className="mb-1 truncate text-[11px] text-slate-400" data-testid="fea-legend-case">{v.envelope ? `Envelope of ${r.cases!.length} load cases` : `Load case: ${v.label}`}</div>}
      <Gradient />
      <div className="mt-1 flex justify-between font-mono">
        <span>0</span><span>{(max / 2).toPrecision(3)}</span><span>{stress ? "≥ " : ""}{max.toPrecision(3)} {unit}</span>
      </div>
      {stress && <div className="mt-1 text-[11px] leading-snug text-slate-500">Scale saturates at the 99th percentile; peak {v.peak.toPrecision(3)} MPa.</div>}
    </div>
  );
}

const fmtHz = (f: number) => (f >= 10000 ? `${(f / 1000).toFixed(1)} kHz` : f >= 1000 ? `${(f / 1000).toFixed(2)} kHz` : `${f.toPrecision(3)} Hz`);
const AXES = ["X", "Y", "Z"];
/** "mostly Z" / "X and Y": the directions a mode moves in, from its kinetic-energy split. */
function motionLabel(m: [number, number, number]) {
  const order = [0, 1, 2].sort((a, b) => m[b] - m[a]);
  if (m[order[0]] > 0.85) return `along ${AXES[order[0]]}`;
  if (m[order[0]] + m[order[1]] > 0.9) return `${AXES[order[0]]} and ${AXES[order[1]]}`;
  return "all directions";
}

const PHASE: Record<string, string> = { bracket: "bracketing", bisect: "bisecting", confirm: "confirming" };

/** Mass against safety factor for every FEA run of a sizing search: the trade-off curve, the
 *  target line, and the lightest point that clears it. Drawn live as runs stream in. */
export function OptTradeoff({ runs, target, unit, chosen }: { runs: OptimizeEval[]; target: number; unit: string; chosen?: number }) {
  const pts = runs.filter((e) => e.valid && e.sf != null && e.mass_g != null);
  if (pts.length < 2) return null;
  const W = 260, H = 120, L = 30, R = 6, T = 6, B = 20;
  const ms = pts.map((e) => e.mass_g!);
  const m0 = Math.min(...ms), m1 = Math.max(...ms);
  const ytop = Math.max(target * 1.25, Math.min(Math.max(...pts.map((e) => e.sf!)), target * 3));
  const x = (m: number) => L + (m1 > m0 ? (m - m0) / (m1 - m0) : 0.5) * (W - L - R);
  const y = (sf: number) => T + (1 - Math.min(sf, ytop) / ytop) * (H - T - B);
  const line = [...pts].sort((a, b) => a.mass_g! - b.mass_g!).map((e) => `${x(e.mass_g!).toFixed(1)},${y(e.sf!).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 w-full" role="img" aria-label="Mass against safety factor for each FEA run: circles meet the limits, squares miss them" data-testid="opt-chart">
      <line x1={L} y1={H - B} x2={W - R} y2={H - B} stroke="rgba(255,255,255,.12)" />
      <line x1={L} y1={T} x2={L} y2={H - B} stroke="rgba(255,255,255,.12)" />
      <line x1={L} y1={y(target)} x2={W - R} y2={y(target)} stroke="#34d399" strokeDasharray="3 3" strokeOpacity={0.6} />
      <text x={W - R} y={y(target) - 3} textAnchor="end" fontSize={8} fill="#34d399">SF {target}</text>
      <text x={L - 3} y={T + 6} textAnchor="end" fontSize={8} fill="#979389">{ytop.toFixed(1)}</text>
      <text x={L - 3} y={H - B} textAnchor="end" fontSize={8} fill="#979389">0</text>
      <text x={L} y={H - 6} fontSize={8} fill="#979389">{m0.toFixed(1)} g</text>
      <text x={W - R} y={H - 6} textAnchor="end" fontSize={8} fill="#979389">{m1.toFixed(1)} g</text>
      <text x={(L + W - R) / 2} y={H - 6} textAnchor="middle" fontSize={8} fill="#88847d">mass → · safety factor ↑</text>
      <polyline points={line} fill="none" stroke="rgba(148,163,184,.35)" />
      {pts.map((e, i) => {
        const pass = e.sf! >= target && (e.ok ?? true);
        const win = chosen != null && e.value === chosen && e.quality === "normal";
        return (
          <g key={i}>
            <title>{`${e.value} ${unit}: SF ${e.sf!.toFixed(2)}, ${e.mass_g!.toFixed(1)} g (${e.quality} mesh), ${pass ? "meets limits" : "misses limits"}`}</title>
            {win && <circle cx={x(e.mass_g!)} cy={y(e.sf!)} r={6} fill="none" stroke="#f0692d" strokeWidth={1.5} />}
            {/* a trial that misses the limits is a square as well as grey: a miss on deflection sits above the SF line */}
            {pass ? <circle cx={x(e.mass_g!)} cy={y(e.sf!)} r={e.quality === "normal" ? 3 : 2.4} fill="#34d399" fillOpacity={e.sf! > ytop ? 0.5 : 1} />
              : <rect x={x(e.mass_g!) - 2.4} y={y(e.sf!) - 2.4} width={4.8} height={4.8} fill="#64748b" fillOpacity={e.sf! > ytop ? 0.5 : 1} />}
          </g>
        );
      })}
    </svg>
  );
}

function OptRuns({ runs, target, unit }: { runs: OptimizeEval[]; target: number; unit: string }) {
  return (
    <table className="mt-1 w-full font-mono text-[11px] text-slate-400">
      <tbody>
        {runs.filter((e) => e.valid).map((e, i) => (
          <tr key={i} className={e.sf! >= target && (e.ok ?? true) ? "" : "text-slate-600"}>
            <td>{e.value} {unit}</td><td className="text-right">SF {e.sf!.toFixed(2)}</td>
            <td className="text-right">{e.mass_g!.toFixed(1)} g</td><td className="pl-2 text-[11px] text-slate-500">{e.quality}</td>
            <td className="pl-2 text-[11px]">{e.sf! >= target && (e.ok ?? true) ? "meets limits" : "misses limits"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const GRAVITY_NOTE = "The part's own weight as a body force on every element. Raise it to model steady acceleration (e.g. 3 g in a vehicle).";

/** One of the face-picking buttons of SupportsAndLoad. A component of its own (not one made inside
 *  SupportsAndLoad on each render), so that pressing it keeps the keyboard focus on it. */
function PickBtn({ mode, icon: Icon, label, count, tone, title }: { mode: "fixture" | "slider" | "load"; icon: typeof Anchor; label: string; count: number; tone: string; title?: string }) {
  const pick = useForge((s) => s.sim.pick), setSim = useForge((s) => s.setSim);
  return (
    <button onClick={() => setSim({ pick: pick === mode ? null : mode })} title={title} aria-pressed={pick === mode} data-testid={`fea-pick-${mode}`}
      className={clsx("flex flex-1 items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[13px] ring-1 transition",
        pick === mode ? `bg-white/[0.08] ${tone} ring-current` : "bg-white/[0.03] text-slate-300 ring-white/10 hover:bg-white/[0.06]")}>
      <Icon size={14} className={tone} />
      <span className="flex-1">{label}</span>
      <span className="rounded bg-white/[0.06] px-1.5 font-mono text-[11px] text-slate-400">{count}</span>
    </button>
  );
}

/** Step 1 of both the FEA and the Generate tab: which faces are fixed, which carry the load,
 *  how much and in which direction. One shared set-up (`sim.fixtures`, `sim.load`). */
export function SupportsAndLoad({ loads = true, sliding = true }: { loads?: boolean; sliding?: boolean }) {
  const { sim, setSim, autoSim, build, toggleSimFace } = useForge();
  const comp = build?.components.find((c) => c.name === sim.component) ?? build?.components[0];
  const chosen = sim.pick === "fixture" ? sim.fixtures : sim.pick === "slider" ? sim.sliders : sim.load.faces;

  return (
    <>
      <div className="mb-1.5 flex items-center justify-between">
        <h4 className="text-[12px] font-semibold text-slate-300">1 · {loads ? "Supports and load" : "Supports"}</h4>
        <button onClick={autoSim} className="flex items-center gap-1 text-[12px] text-accent-soft hover:text-slate-50"><Lightbulb size={12} />Suggest</button>
      </div>
      <div className="flex gap-1.5">
        <PickBtn mode="fixture" icon={Anchor} label="Fixed faces" count={sim.fixtures.length} tone="text-emerald-400" />
        {loads && <PickBtn mode="load" icon={ArrowDownToLine} label="Loaded faces" count={sim.load.faces.length} tone="text-orange-400" />}
      </div>
      {sliding && (
        <div className="mt-1.5 flex">
          <PickBtn mode="slider" icon={MoveHorizontal} label="Sliding faces (rollers, pins)" count={sim.sliders.length} tone="text-sky-400"
            title="A sliding support stops a face moving in or out but lets it slide. A flat face rests on a frictionless surface; a bore sits on a pin and can turn." />
        </div>
      )}
      {sim.setupText && !sim.pick && loads && (
        <div className="mt-1.5 text-[12px] leading-snug text-slate-500">Suggested: {sim.setupText}</div>
      )}
      {sim.pick && (
        <div className="mt-1.5 flex items-center gap-1.5 rounded-md bg-sky-500/10 px-2 py-1.5 text-[12px] text-sky-200 ring-1 ring-sky-500/20">
          <MousePointerClick size={12} />{sim.pick === "slider" ? "Click faces in the viewport to put them on sliding supports (click again to remove)."
            : `Click faces in the viewport to ${sim.pick === "fixture" ? "fix" : "load"} them (click again to remove).`}
          <button onClick={() => setSim({ pick: null })} aria-label="Cancel picking" className="hit ml-auto text-sky-300/70 hover:text-sky-100"><X size={12} /></button>
        </div>
      )}
      {sim.pick && comp && (
        <FacePicker key={comp.name} className="mt-1.5" components={[comp]} onPick={toggleSimFace}
          action={(_, f) => (chosen.includes(f) ? "Remove this face" : "Add this face")} />
      )}

      {loads && <div className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-2">
        <label className="flex flex-col gap-1 text-[11px] text-slate-500">Force (N)
          <input type="number" value={sim.load.force_n} min={0} step={10}
            onChange={(e) => setSim({ load: { ...sim.load, force_n: Number(e.target.value) }, result: null })}
            className="rounded-md bg-white/[0.04] px-2 py-1.5 font-mono text-[13px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus:ring-2 focus:ring-accent-soft" />
          <span className="text-[11px] text-slate-500">≈ {(sim.load.force_n / 9.81).toFixed(2)} kg weight</span>
        </label>
        <label className="flex flex-col gap-1 text-[11px] text-slate-500">Direction
          <select value={dirKey(sim.load.direction)}
            onChange={(e) => setSim({ load: { ...sim.load, direction: DIRS.find((d) => dirKey(d.v) === e.target.value)!.v }, result: null })}
            className="rounded-md bg-white/[0.04] px-2 py-1.5 text-[13px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
            {DIRS.map((d) => <option key={dirKey(d.v)} value={dirKey(d.v)}>{d.label}</option>)}
          </select>
        </label>
      </div>}
    </>
  );
}

/** Natural frequencies: fixed faces only (none: the part is free in space), then a table of
 *  modes; the picked one is animated in the viewport. */
function ModalSection() {
  const { build, sim, setSim, runModal } = useForge();
  if (!build) return null;
  const mo = sim.modal;
  const mine = mo.hash === build.spec_hash;
  const r = mine ? mo.result : null;
  const stale = !!mo.result && !mine;
  const pct = (v: number) => (v >= 0.995 ? "100" : v < 0.005 ? "0" : (100 * v).toFixed(0));
  return (
    <>
      <SupportsAndLoad loads={false} />
      <div className="mt-1.5 text-[11px] leading-snug text-slate-500" data-testid="modal-support-note">
        {sim.fixtures.length + sim.sliders.length
          ? `${[sim.fixtures.length ? `${sim.fixtures.length} fixed face${sim.fixtures.length === 1 ? "" : "s"}` : "",
                sim.sliders.length ? `${sim.sliders.length} sliding face${sim.sliders.length === 1 ? "" : "s"}` : ""].filter(Boolean).join(" and ")}: the part vibrates from its mounting.`
          : "No fixed faces: the part is free in space, as if hanging on a thread."}
      </div>
      <div className="mt-2 flex items-center gap-2">
        <span className="text-[11px] text-slate-500">Mesh</span>
        {(["coarse", "normal", "fine"] as const).map((q) => (
          <button key={q} aria-pressed={sim.quality === q} onClick={() => setSim({ quality: q, modal: { ...mo, result: null, error: null } })}
            className={clsx("rounded-md px-2 py-0.5 text-[12px] ring-1", sim.quality === q ? "bg-white/[0.08] text-slate-100 ring-white/20" : "text-slate-500 ring-transparent hover:text-slate-300")}>{q}</button>
        ))}
      </div>
      <button disabled={mo.running} onClick={runModal} data-testid="modal-run"
        className="mt-3 flex w-full items-center justify-center gap-2 rounded-md bg-accent py-2 text-[13px] font-semibold text-on-accent transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-white/[0.07] disabled:text-slate-500">
        {mo.running ? <><span role="status" className="contents"><Loader2 size={14} className="animate-spin" />Meshing and solving… <Elapsed /></span></> : <><AudioWaveform size={14} />Find natural frequencies</>}
      </button>
      {mo.error && <div role="alert" className="mt-2 rounded-md bg-red-500/10 p-2 text-[12px] text-red-200 ring-1 ring-red-500/20" data-testid="modal-error">{mo.error}</div>}
      {stale && <div className="mt-2 rounded-md bg-amber-500/10 p-2 text-[12px] text-amber-200 ring-1 ring-amber-500/20">The design changed since this analysis — run it again.</div>}
      {mo.changed && !mo.running && !stale && <div role="status" className="mt-2 rounded-md bg-amber-500/10 p-2 text-[12px] text-amber-200 ring-1 ring-amber-500/20">The set-up changed while this was being solved, so that result is not shown. Run it again.</div>}
      <div role="status" className="sr-only">{r && !mo.running ? `Lowest natural frequency found: ${fmtHz(r.modes[0].frequency_hz)}` : ""}</div>
      {r && (
        <div className="mt-4" data-testid="modal-results">
          <div className="mb-1.5 flex items-center justify-between">
            <h4 className="text-[12px] font-semibold text-slate-300">2 · Natural frequencies</h4>
            <label className="flex items-center gap-1.5 text-[12px] text-slate-400">
              <input type="checkbox" checked={sim.show} onChange={(e) => setSim({ show: e.target.checked })} />show on part
            </label>
          </div>
          <div className="border-t border-white/[0.09] pb-1 pt-2">
            <div className="text-[11px] text-slate-500">Lowest natural frequency</div>
            <div className="font-mono text-[18px] font-semibold text-slate-100" data-testid="modal-f1">{fmtHz(r.modes[0].frequency_hz)}</div>
            <div className="text-[11px] text-slate-500">
              Shaking or a motor running near this frequency makes the part resonate. {r.mass_g.toPrecision(3)} g of {r.material.name}.
            </div>
          </div>
          <table className="mt-2 w-full text-[12px] text-slate-300" data-testid="modal-table">
            <thead><tr className="text-[11px] font-medium text-slate-500">
              <td className="py-0.5">mode</td><td className="text-right">frequency</td><td className="pl-2">moves</td>
              <td className="text-right" title="Effective modal mass, as a share of the part's mass: how strongly shaking the supports along X, Y or Z excites this mode. A high share means that shaking sets this mode going; near 0 means that shaking hardly moves it.">mass X / Y / Z %</td>
            </tr></thead>
            <tbody>
              {r.modes.map((m, i) => (
                <tr key={m.index} onClick={() => setSim({ show: true, modal: { ...mo, selected: i } })} data-testid={`modal-row-${m.index}`}
                  className={clsx("cursor-pointer", i === mo.selected ? "bg-white/[0.07] text-slate-100" : "hover:bg-white/[0.03]")}>
                  <td className="rounded-l py-1 pl-1.5 font-mono"><button aria-pressed={i === mo.selected} aria-label={`Show mode ${m.index}`} className="hit">{m.index}</button></td>
                  <td className="text-right font-mono">{fmtHz(m.frequency_hz)}</td>
                  <td className="pl-2 text-slate-400">{motionLabel(m.motion)}</td>
                  <td className="rounded-r pr-1.5 text-right font-mono text-slate-400">{m.effective_mass_fraction.map(pct).join(" / ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-1 text-[11px] leading-snug text-slate-500" data-testid="modal-mass-note">
            mass X / Y / Z %: how strongly shaking the supports along X, Y or Z excites this mode (effective modal mass, as a share of the part&apos;s mass). Near 0 means that shaking hardly sets it going.
          </div>
          <div className="mt-2 flex items-center gap-2">
            <label className="flex items-center gap-1.5 text-[12px] text-slate-400">
              <input type="checkbox" data-testid="modal-animate" checked={mo.animate} onChange={(e) => setSim({ modal: { ...mo, animate: e.target.checked } })} />animate
            </label>
            <span className="ml-auto text-[11px] text-slate-500">amplitude</span>
            <input type="range" min={0} max={2} step={0.05} value={sim.deform} onChange={(e) => setSim({ deform: Number(e.target.value) })} className="w-24 accent-accent" aria-label="Deformation scale" />
          </div>
          <div className="mt-2 font-mono text-[11px] leading-relaxed text-slate-500">
            {r.mesh.elements.toLocaleString()} {r.mesh.element}s · {r.mesh.dofs.toLocaleString()} dofs · h {r.mesh.size_mm} mm ·
            mesh {r.timing_ms.mesh} ms · solve {r.timing_ms.solve} ms · E {r.material.e_mpa} MPa ν {r.material.nu} ρ {r.material.density} g/cm³
          </div>
          <ul className="mt-2 space-y-1 text-[12px] leading-snug text-slate-400">
            {r.notes.map((n) => <li key={n} className="flex gap-1.5"><span className="text-slate-600">•</span>{n}</li>)}
          </ul>
        </div>
      )}
    </>
  );
}

export default function SimulatePanel() {
  const { build, sim, setSim, runSim, runConvergence, health, units, project, optimizeFromChat, busy } = useForge();
  const [targetSf, setTargetSf] = useState(2);
  const [maxDefl, setMaxDefl] = useState<number | "">("");
  if (!build) return <div className="p-4 text-[13px] text-slate-500">No design yet.</div>;
  if (health && health.fea === false) {
    return <div className="p-4 text-[13px] text-slate-400">FEA isn&apos;t available on this server (the gmsh mesher isn&apos;t installed for its platform).</div>;
  }
  const comp = sim.component ?? build.components[0]?.name;
  const stale = sim.result && sim.resultHash !== build.spec_hash;
  const r = sim.result && !stale ? sim.result : null;
  const v = r ? feaView(sim) : null;
  // the lowest of the three measures, when it is not the percentile tile's own and is lower than it; also when the gap
  // is small but the two read differently: one under 1 (the material's strength exceeded at
  // this load) and the other not, or either side of the tile's colour bands (1.2, 2). A p99 of 1.0005 printed "1.00"
  // hid a hot spot of 0.996 that the verdict is based on.
  const band = (x: number) => (x < 1 ? 0 : x < 1.2 ? 1 : x < 2 ? 2 : 3);
  const low = v?.load && v.load.basis !== "p99" && v.load.factor < v.sf_p99 &&
    (v.load.factor < v.sf_p99 - 0.005 || band(v.load.factor) !== band(v.sf_p99)) ? v.load : null;
  const cases = simCases(sim);
  const asked = !!sim.ask && sim.ask.projectId === project?.id && sim.ask.hash === build.spec_hash;
  const kindBtn = (on: boolean) => clsx("flex-1 rounded-md py-1 text-[12px] transition", on ? "bg-white/[0.08] text-slate-100" : "text-slate-500 hover:text-slate-300");
  const kindSwitch = (
    <div className="mb-3 flex gap-0.5 rounded-lg bg-white/[0.02] p-0.5 ring-1 ring-white/[0.06]">
      <button data-testid="fea-kind-static" aria-pressed={sim.kind === "static"} onClick={() => setSim({ kind: "static", pick: null })} className={kindBtn(sim.kind === "static")}>Stress and deflection</button>
      <button data-testid="fea-kind-modal" aria-pressed={sim.kind === "modal"} onClick={() => setSim({ kind: "modal", pick: sim.pick === "load" ? null : sim.pick })} className={kindBtn(sim.kind === "modal")}>Vibration</button>
    </div>
  );
  if (sim.kind === "modal") {
    return (
      <div className="h-full overflow-y-auto px-3 py-3 text-[13px]">
        {kindSwitch}
        <p className="mb-3 text-[12px] leading-snug text-slate-400">
          Natural frequencies and mode shapes of the part, from the same finite-element model (stiffness and mass of the exact
          CAD geometry), validated against beam theory.
          {build.components.length > 1 && <> Analysing <span className="text-slate-200">{comp}</span>.</>}
        </p>
        <ModalSection />
        <p className="mt-4 text-[11px] leading-snug text-slate-500">
          Not a certification: linear, undamped, ideal supports, solid isotropic material.
        </p>
      </div>
    );
  }
  const ready = sim.fixtures.length + sim.sliders.length > 0 && ((sim.load.faces.length > 0 && sim.load.force_n !== 0) || sim.gravity > 0);
  const conv = sim.conv && sim.conv.hash === build.spec_hash ? sim.conv : null;
  const fmt = (v: number, d = 3) => (Number.isFinite(v) ? v.toPrecision(d) : "∞");
  // a safety factor: one just under 1 (0.9999) must never read "1.00", so it gets the digits that show it is below
  const fmtSf = (x: number) => {
    for (let d = 3; d <= 6; d++) if (x >= 1 || Number(x.toPrecision(d)) < 1) return fmt(x, d);
    return "<1";
  };

  return (
    <div className="h-full overflow-y-auto px-3 py-3 text-[13px]">
      {/* a question from the chat lands on this tab: its first estimate, then its written answer, before anything else */}
      <AskCard where="fea" />
      {kindSwitch}
      <p className="text-[12px] leading-snug text-slate-400">
        A stress check on the real CAD shape, for a steady load.
        {build.components.length > 1 && <> Analysing <span className="text-slate-200">{comp}</span>.</>}
      </p>
      <details className="mb-3 text-[12px] leading-snug text-slate-500">
        <summary className="cursor-pointer select-none py-1 hover:text-slate-200">How it works</summary>
        Linear-static finite-element analysis (gmsh tetrahedral mesh, 10-node quadratic elements), validated against beam
        theory and hole stress-concentration factors.
      </details>

      <SupportsAndLoad />
      <div className="mt-2" data-testid="fea-cases">
        {sim.extraCases.map((c, k) => (
          <div key={k} className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-500">
            <span className="w-16 shrink-0">Also, alone:</span>
            <input type="number" value={c.force_n} min={0} step={10} aria-label={`Load case ${k + 2} force in newtons`}
              onChange={(e) => setSim({ extraCases: sim.extraCases.map((x, i) => (i === k ? { ...x, force_n: Number(e.target.value) } : x)), result: null })}
              className="w-16 rounded-md bg-white/[0.04] px-1.5 py-1 font-mono text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft" />
            <span>N</span>
            <select value={dirKey(c.direction)} aria-label={`Load case ${k + 2} direction`}
              onChange={(e) => setSim({ extraCases: sim.extraCases.map((x, i) => (i === k ? { ...x, direction: DIRS.find((d) => dirKey(d.v) === e.target.value)!.v } : x)), result: null })}
              className="flex-1 rounded-md bg-white/[0.04] px-1.5 py-1 text-[12px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
              {DIRS.map((d) => <option key={dirKey(d.v)} value={dirKey(d.v)}>{d.label}</option>)}
            </select>
            <button onClick={() => setSim({ extraCases: sim.extraCases.filter((_, i) => i !== k), result: null })}
              aria-label={`Remove load case ${k + 2}`} className="hit text-slate-500 hover:text-slate-200"><X size={12} /></button>
          </div>
        ))}
        {sim.extraCases.length < 3 && (
          <button data-testid="fea-add-case"
            onClick={() => setSim({ extraCases: [...sim.extraCases, { force_n: Math.max(1, Math.round(sim.load.force_n / 2)), direction: [0, 1, 0] }], result: null })}
            title="Another load on the same faces that the part must also carry, on its own (for example a sideways knock). Each case is analysed separately on the same mesh, and the envelope shows the worst of them at every point."
            className="mt-1 flex items-center gap-1 text-[12px] text-slate-400 hover:text-slate-200">
            <Plus size={11} />Add a load case
          </button>
        )}
      </div>
      <div className="mt-2 flex items-center gap-2 text-[11px] text-slate-500" title={GRAVITY_NOTE}>
        <span id="fea-gravity-note" className="sr-only">{GRAVITY_NOTE}</span>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" data-testid="fea-gravity" checked={sim.gravity > 0} aria-describedby="fea-gravity-note"
            onChange={(e) => setSim({ gravity: e.target.checked ? 1 : 0, result: null })} />
          Self-weight (−Z)
        </label>
        {sim.gravity > 0 && (
          <label className="flex items-center gap-1">×
            <input type="number" min={0.1} max={1000} step={0.5} value={sim.gravity} aria-label="Self-weight multiplier (g)" aria-describedby="fea-gravity-note"
              onChange={(e) => setSim({ gravity: Math.max(0, Number(e.target.value)), result: null })}
              className="w-14 rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[12px] text-slate-100 ring-1 ring-white/10" />
            g
          </label>
        )}
      </div>
      <div className="mt-2 flex items-center gap-2">
        <span className="text-[11px] text-slate-500">Mesh</span>
        {(["coarse", "normal", "fine"] as const).map((q) => (
          <button key={q} aria-pressed={sim.quality === q} onClick={() => setSim({ quality: q, result: null })}
            className={clsx("rounded-md px-2 py-0.5 text-[12px] ring-1", sim.quality === q ? "bg-white/[0.08] text-slate-100 ring-white/20" : "text-slate-500 ring-transparent hover:text-slate-300")}>{q}</button>
        ))}
      </div>

      <button disabled={!ready || sim.running} onClick={() => runSim()}
        className="mt-3 flex w-full items-center justify-center gap-2 rounded-md bg-accent py-2 text-[13px] font-semibold text-on-accent transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-white/[0.07] disabled:text-slate-500">
        {sim.running ? <><span role="status" className="contents"><Loader2 size={14} className="animate-spin" />Meshing and solving… <Elapsed /></span></>
          : <><Play size={14} />Run analysis{cases.length ? ` (${cases.length} load cases)` : ""}</>}
      </button>
      {!ready && !sim.running && <div className="mt-1.5 text-center text-[11px] text-slate-500">Pick at least one fixed or sliding face and a loaded face (or turn on self-weight), or press Suggest.</div>}
      {sim.error && <div role="alert" className="mt-2 rounded-md bg-red-500/10 p-2 text-[12px] text-red-200 ring-1 ring-red-500/20">{sim.error}</div>}
      {stale && <div className="mt-2 rounded-md bg-amber-500/10 p-2 text-[12px] text-amber-200 ring-1 ring-amber-500/20">The design changed since this analysis — run it again.</div>}
      {sim.changed && !sim.running && !stale && <div role="status" className="mt-2 rounded-md bg-amber-500/10 p-2 text-[12px] text-amber-200 ring-1 ring-amber-500/20">The set-up changed while this was being solved, so that result is not shown. Run it again.</div>}
      {/* a run started by a question in the chat is announced once, by its written answer (AskCard, above) */}
      <div role="status" className="sr-only">{v && !sim.running && !asked ? `Analysis finished, safety factor from the 99th-percentile stress ${fmtSf(v.sf_p99)}` +
        (low ? `; ${low.is} at ${fmtSf(low.factor)} times the load` : "") : ""}</div>

      {r && v && (
        <div className="mt-4">
          <div className="mb-1.5 flex items-center justify-between">
            <h4 className="text-[12px] font-semibold text-slate-300">2 · Results</h4>
            <label className="flex items-center gap-1.5 text-[12px] text-slate-400">
              <input type="checkbox" checked={sim.show} onChange={(e) => setSim({ show: e.target.checked })} />show on part
            </label>
          </div>
          {r.cases && r.envelope && (
            <div className="mb-2 rounded-lg bg-white/[0.02] p-2 ring-1 ring-white/[0.06]">
              <table className="w-full text-[12px] text-slate-300" data-testid="fea-case-table">
                <thead><tr className="text-[11px] font-medium text-slate-500">
                  <td className="py-0.5">load case</td><td className="text-right">safety factor</td><td className="text-right">p99 MPa</td><td className="pl-3 text-right">defl. mm</td>
                </tr></thead>
                <tbody>
                  {/* a row takes the click of the button in it, so the keyboard works too */}
                  {r.cases.map((c, i) => {
                    const on = typeof sim.caseView === "number" ? sim.caseView === i : sim.caseView === null && i === governingCase(r);
                    return (
                      <tr key={c.name} onClick={() => setSim({ caseView: i, show: true })} data-testid={`fea-case-${i}`}
                        className={clsx("cursor-pointer", on ? "bg-white/[0.07] text-slate-100" : "hover:bg-white/[0.03]")}>
                        <td className="rounded-l py-1 pl-1.5"><button aria-pressed={on} className="text-left">{c.name}</button>{r.verdict.case !== null && i === governingCase(r) && <span className="ml-1.5 text-[11px] text-amber-300">governs</span>}</td>
                        <td className={clsx("text-right font-mono", sfTone(c.verdict?.safety_factor ?? c.results.safety_factor_p99))}>{fmt(c.verdict?.safety_factor ?? c.results.safety_factor_p99)}</td>
                        <td className="text-right font-mono">{fmt(c.results.p99_von_mises_mpa)}</td>
                        <td className="rounded-r pl-3 pr-1.5 text-right font-mono">{fmt(c.results.max_displacement_mm)}</td>
                      </tr>
                    );
                  })}
                  <tr onClick={() => setSim({ caseView: "envelope", show: true })} data-testid="fea-case-envelope"
                    className={clsx("cursor-pointer border-t border-white/[0.06]", sim.caseView === "envelope" ? "bg-white/[0.07] text-slate-100" : "hover:bg-white/[0.03]")}>
                    <td className="rounded-l py-1 pl-1.5" title="The highest stress of any case at each point of the part"><button aria-pressed={sim.caseView === "envelope"} className="text-left">Envelope (worst anywhere)</button>{r.verdict.case === null && <span className="ml-1.5 text-[11px] text-amber-300">governs</span>}</td>
                    <td className={clsx("text-right font-mono", sfTone(r.envelope.safety_factor_p99))}>{fmt(r.envelope.safety_factor_p99)}</td>
                    <td className="text-right font-mono">{fmt(r.envelope.p99_von_mises_mpa)}</td>
                    <td className="rounded-r pr-1.5 text-right font-mono">{fmt(r.envelope.max_displacement_mm)}</td>
                  </tr>
                </tbody>
              </table>
              <p className="mt-1 text-[11px] leading-snug text-slate-500">Each case is analysed on its own (they are not added together). Click a row to show it on the part.</p>
            </div>
          )}
          <div className="grid grid-cols-2 gap-x-4 gap-y-2" data-testid="fea-results">
            <div className="border-t border-white/[0.09] pb-1 pt-2">
              <div className="text-[11px] text-slate-500">Safety factor (99th-percentile stress)</div>
              <div className={clsx("font-mono text-[18px] font-semibold", sfTone(v.sf_p99))}>{fmtSf(v.sf_p99)}</div>
              <div className="text-[11px] text-slate-500">vs {r.material.strength_kind} {r.material.strength_mpa} MPa · at the single highest point: <span data-testid="fea-peak-sf">{fmt(v.sf_peak)}</span></div>
            </div>
            <div className="border-t border-white/[0.09] pb-1 pt-2">
              <div className="text-[11px] text-slate-500">von Mises (p99)</div>
              <div className="font-mono text-[18px] font-semibold text-slate-100">{fmt(v.p99)}<span className="ml-1 text-[12px] text-slate-500">MPa</span></div>
              <div className="text-[11px] text-slate-500">peak {fmt(v.peak)} MPa</div>
            </div>
            <div className="border-t border-white/[0.09] pb-1 pt-2">
              <div className="text-[11px] text-slate-500">Max deflection</div>
              <div className="font-mono text-[18px] font-semibold text-slate-100">
                {units === "in" ? (v.max_disp / 25.4).toPrecision(3) : v.max_disp.toPrecision(3)}
                <span className="ml-1 text-[12px] text-slate-500">{units}</span>
              </div>
            </div>
            <div className="border-t border-white/[0.09] pb-1 pt-2" title="Reaction forces at the supports must balance the applied load">
              <div className="text-[11px] text-slate-500">Equilibrium</div>
              {v.results ? <>
                <div className="font-mono text-[13px] font-semibold text-emerald-300">ΣR + ΣF ≈ {v.results.equilibrium_error.toExponential(0)}</div>
                <div className="text-[11px] text-slate-500">reactions {v.results.reaction_n.map((x) => (x.toFixed(1) === "-0.0" ? "0.0" : x.toFixed(1))).join(" / ")} N</div>
                {!!v.results.gravity_g && <div className="text-[11px] text-slate-500">incl. weight {fmt(v.results.body_force_n ?? 0)} N{v.results.gravity_g !== 1 ? ` at ${v.results.gravity_g} g` : ""}</div>}
              </> : <div className="text-[11px] leading-snug text-slate-500">Checked per load case: pick one above.</div>}
            </div>
          </div>
          <p className="mt-2 text-[12px] leading-snug text-slate-300" data-testid="fea-verdict">
            Verdict{r.cases?.length ? " over all load cases" : ""}: <span className="font-semibold">{r.verdict.text}</span>, on a safety factor
            of <span className={clsx("font-mono font-semibold", sfTone(r.verdict.safety_factor))}>{fmtSf(r.verdict.safety_factor)}</span>
            {r.verdict.case ? ` in “${r.verdict.case}”` : r.cases?.length ? " of the envelope" : ""}
            {r.verdict.reason ? `: ${r.verdict.reason}.` : " (99th-percentile stress)."}
          </p>
          <p className="mt-2 text-[11px] leading-snug text-slate-500" data-testid="fea-basis">
            The verdict rests on the 99th-percentile stress, which leaves out the 1 % of the part&apos;s volume with the highest
            stress, unless a lower factor overrules it: when every way through the part from the load to the supports is more
            stressed than that, or when the stress is over the strength away from the supports and sharp corners. The safety
            factor at the single highest point is the smaller figure beside it. It does not change the number, but
            while the highest stress away from supports and sharp corners has a factor under 1.2, the words never say “with margin”.
          </p>
          {/* the tile above is the 99th percentile by volume: bending puts its highest stress in a thin layer the
              percentile leaves out, so the lowest of the backend's three factors is shown beside it when it is lower */}
          {/* the factor is the shown case's own; on the envelope, the lowest of the cases, named */}
          {low && (
            <div className="mt-2 rounded-md bg-white/[0.03] p-2 text-[12px] leading-snug text-slate-300 ring-1 ring-white/[0.06]" data-testid="fea-lowest">
              {low.of !== null && <>Lowest of the individual cases, in “{low.of}”: </>}
              {low.of !== null ? low.is : low.is[0].toUpperCase() + low.is.slice(1)} at {fmtSf(low.factor)} × {low.of !== null ? "that case's load" : r.cases?.length ? "this case's load" : "this load"}:
              a safety factor of{" "}
              <span className={clsx("font-mono font-semibold", sfTone(low.factor))} data-testid="fea-lowest-factor">{fmtSf(low.factor)}</span>{" "}
              there. The figure above is the 99th percentile over the part&apos;s volume, which can miss a localized stress concentration.
            </div>
          )}
          <div className="mt-2 flex items-center gap-2">
            {(["stress", "displacement"] as const).map((f) => (
              <button key={f} aria-pressed={sim.field === f} onClick={() => setSim({ field: f })}
                className={clsx("rounded-md px-2 py-0.5 text-[12px] ring-1", sim.field === f ? "bg-white/[0.08] text-slate-100 ring-white/20" : "text-slate-500 ring-transparent hover:text-slate-300")}>{f}</button>
            ))}
            <span className="ml-auto text-[11px] text-slate-500">deform</span>
            <input type="range" min={0} max={2} step={0.05} value={sim.deform} onChange={(e) => setSim({ deform: Number(e.target.value) })} className="w-24 accent-accent" aria-label="Deformation scale" />
          </div>
          <div className="mt-2 font-mono text-[11px] leading-relaxed text-slate-500">
            {r.mesh.elements.toLocaleString()} {r.mesh.element}s · {r.mesh.dofs.toLocaleString()} dofs · h {r.mesh.size_mm} mm ·
            mesh {r.timing_ms.mesh} ms · solve {r.timing_ms.solve} ms · {r.material.name} E {r.material.e_mpa} MPa ν {r.material.nu}
          </div>
          {v.label && <div className="mt-1.5 text-[11px] text-slate-500" data-testid="fea-shown-case">Showing {v.envelope ? `the envelope of ${r.cases!.length} load cases` : `load case “${v.label}”`}.</div>}
          <ul className="mt-2 space-y-1 text-[12px] leading-snug text-slate-400">
            {v.notes.map((n) => <li key={n} className="flex gap-1.5"><span className="text-slate-600">•</span>{n}</li>)}
          </ul>
          <div className="mt-3 rounded-lg bg-white/[0.02] p-2.5 ring-1 ring-white/[0.06]" data-testid="fea-convergence">
            <div className="flex items-center gap-2">
              <span className="text-[12px] font-semibold text-slate-300">Mesh convergence</span>
              <button disabled={!ready || conv?.running || sim.running} onClick={runConvergence}
                className="ml-auto flex items-center gap-1.5 rounded-md bg-white/[0.06] px-2 py-1 text-[12px] text-slate-100 ring-1 ring-white/10 hover:bg-white/[0.1] disabled:opacity-40">
                {conv?.running ? <><Loader2 size={11} className="animate-spin" />{conv.rows.length}/3 meshes <Elapsed /></> : <><Grid3x3 size={11} />Check</>}
              </button>
            </div>
            {!conv && <p className="mt-1 text-[11px] leading-snug text-slate-500">Re-runs this analysis on coarse, normal and fine meshes to show the answer doesn&apos;t depend on the mesh.</p>}
            {conv && conv.rows.length > 0 && (
              <table className="mt-1.5 w-full font-mono text-[11px] text-slate-400">
                <thead><tr className="text-[11px] text-slate-500"><td>mesh</td><td className="text-right">dofs</td><td className="text-right">p99 MPa</td><td className="text-right">peak</td><td className="text-right">defl. mm</td></tr></thead>
                <tbody>
                  {conv.rows.map((x) => (
                    <tr key={x.quality}><td>{x.quality}</td><td className="text-right">{x.dofs.toLocaleString()}</td>
                      <td className="text-right">{fmt(x.p99_von_mises_mpa)}</td><td className="text-right">{fmt(x.max_von_mises_mpa)}</td>
                      <td className="text-right">{fmt(x.max_displacement_mm)}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            {conv?.result && (
              <p className={clsx("mt-1.5 text-[12px] leading-snug", conv.result.verdict === "converged" ? "text-emerald-300"
                : conv.result.verdict === "nearly converged" ? "text-amber-300" : "text-red-300")}>
                <span className="font-semibold capitalize">{conv.result.verdict}.</span> {conv.result.text}
              </p>
            )}
            {conv?.error && <p role="alert" className="mt-1.5 text-[12px] text-red-300">{conv.error}</p>}
            {/* always there, so that a screen reader hears the start, each mesh done and the verdict (an error is an alert) */}
            <div role="status" className="sr-only">
              {conv?.running ? `Checking mesh convergence: ${conv.rows.length} of 3 meshes done`
                : conv?.result ? `Mesh convergence: ${conv.result.verdict}. ${conv.result.text}` : ""}
            </div>
          </div>
        </div>
      )}
      {SIZABLE.includes(build.spec.template) && (
        <div className="mt-5 rounded-lg bg-white/[0.02] p-2.5 ring-1 ring-white/[0.06]">
          <h4 className="text-[12px] font-semibold text-slate-300">3 · Size it for this load</h4>
          <p className="mt-1 text-[12px] leading-snug text-slate-500">
            Finds the lightest {SIZABLE_LABEL[build.spec.template]} that still reaches the safety factor under {sim.load.force_n} N,
            with repeated FEA (bisection on a coarse mesh, confirmed on the fine mesh), and saves it as a new version.
            It uses FORGE&apos;s suggested supports and load direction for this part, not ones you picked above.
          </p>
          <div className="mt-2 flex items-center gap-2">
            <label className="text-[11px] text-slate-500">Safety factor
              <input type="number" min={1} max={20} step={0.1} value={targetSf} onChange={(e) => setTargetSf(Number(e.target.value))}
                className="ml-1.5 w-14 rounded-md bg-white/[0.04] px-1.5 py-1 font-mono text-[13px] text-slate-100 ring-1 ring-white/10" />
            </label>
            <label className="text-[11px] text-slate-500" title="Optional stiffness limit">Max defl. (mm)
              <input type="number" min={0} step={0.1} value={maxDefl} placeholder="—"
                onChange={(e) => setMaxDefl(e.target.value === "" ? "" : Number(e.target.value))}
                className="ml-1.5 w-14 rounded-md bg-white/[0.04] px-1.5 py-1 font-mono text-[13px] text-slate-100 ring-1 ring-white/10" />
            </label>
            <button disabled={!project || !!busy || sim.opt?.running || !(sim.load.force_n > 0)}
              onClick={() => project && optimizeFromChat(project.id, sim.load.force_n, targetSf, maxDefl || undefined)}
              className="ml-auto flex items-center gap-1.5 rounded-md bg-white/[0.06] px-2.5 py-1.5 text-[12px] font-medium text-slate-100 ring-1 ring-white/10 hover:bg-white/[0.1] disabled:opacity-40">
              {sim.opt?.running ? <><Loader2 size={12} className="animate-spin" />Sizing… <Elapsed /></> : <><Feather size={12} />Optimise</>}
            </button>
          </div>
          {sim.opt?.error && <div role="alert" className="mt-2 text-[12px] text-red-300">{sim.opt.error}</div>}
          {/* always there: the outcome is read out on this tab too (the chat, which also has it, is on another) */}
          <div role="status" className="sr-only" data-testid="opt-status">
            {sim.opt?.result && sim.opt.saved !== undefined
              ? `Sizing finished: ${inSentence(sim.opt.result.label)} ${sim.opt.result.from} → ${sim.opt.result.to} ${sim.opt.result.unit}, ${sim.opt.saved != null ? `saved as version ${sim.opt.saved}` : "not saved as a version"}.`
              : ""}
          </div>
          {sim.opt?.running && sim.opt.start && (
            <div className="mt-2" data-testid="opt-live">
              <div className="text-[12px] text-slate-400">
                Sizing {inSentence(sim.opt.start.label)} from {sim.opt.start.from} {sim.opt.start.unit} ·{" "}
                {sim.opt.runs.length} FEA run{sim.opt.runs.length === 1 ? "" : "s"} so far
                {sim.opt.runs.length > 0 && <> · {PHASE[sim.opt.runs[sim.opt.runs.length - 1].phase ?? ""] ?? ""}</>}
              </div>
              <OptTradeoff runs={sim.opt.runs} target={sim.opt.start.target_sf} unit={sim.opt.start.unit} />
              <OptRuns runs={sim.opt.runs} target={sim.opt.start.target_sf} unit={sim.opt.start.unit} />
            </div>
          )}
          {sim.opt?.result && (
            <div className="mt-2" data-testid="opt-result">
              <div className="text-[12px] text-emerald-300">
                {sim.opt.result.label} {sim.opt.result.from} → {sim.opt.result.to} {sim.opt.result.unit} ·
                mass {sim.opt.result.mass_change_pct.toFixed(1)} % · SF {sim.opt.result.final.sf!.toFixed(2)} ·
                defl. {sim.opt.result.final.max_disp_mm!.toPrecision(2)} mm
              </div>
              <div className="text-[11px] text-slate-400" data-testid="opt-note">{sim.opt.result.note} Sizing is stricter than Goals and the result above: it also counts the most stressed spot at a hole or an edge.</div>
              <div className="text-[11px] text-slate-400">
                Under more load, {sim.opt.result.final.load_is} at ≈ {(sim.opt.result.load_n * sim.opt.result.final.load_factor!).toFixed(0)} N.
              </div>
              <OptTradeoff runs={sim.opt.result.evaluations} target={sim.opt.result.target_sf} unit={sim.opt.result.unit}
                chosen={sim.opt.result.to} />
              <OptRuns runs={sim.opt.result.evaluations} target={sim.opt.result.target_sf} unit={sim.opt.result.unit} />
            </div>
          )}
        </div>
      )}
      <p className="mt-4 text-[11px] leading-snug text-slate-500">
        Not a certification: linear elasticity, small deflections, ideal supports. Validate safety-critical parts by test.
      </p>
    </div>
  );
}
