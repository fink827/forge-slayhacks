"use client";
import { AlertTriangle, CheckCircle2, CircleDashed, Info, XCircle } from "lucide-react";
import { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";
import clsx from "clsx";
import { api } from "@/lib/api";
import { fmtArea, fmtLen, fmtVol, useForge } from "@/lib/store";
import type { AssemblyMate, Check, FitResult, FlatPattern, Views } from "@/lib/types";
import { ReviewCard } from "./Review";

const KIND: Record<Check["kind"], { label: string; cls: string; tip: string }> = {
  geometric: { label: "Measured", cls: "bg-emerald-500/10 text-emerald-300 ring-emerald-500/25", tip: "Computed from the actual B-rep / mesh geometry" },
  estimate: { label: "Estimate", cls: "bg-sky-500/10 text-sky-300 ring-sky-500/25", tip: "Simplified engineering formula with stated assumptions" },
  rule: { label: "Rule", cls: "bg-violet-500/10 text-violet-300 ring-violet-500/25", tip: "Design-for-manufacture guideline" },
};
const STATUS = {
  pass: { icon: CheckCircle2, cls: "text-emerald-400" },
  warn: { icon: AlertTriangle, cls: "text-amber-400" },
  fail: { icon: XCircle, cls: "text-red-400" },
  info: { icon: Info, cls: "text-sky-400" },
};

/** Mates that differ only in one number ("Screw 1 …" to "Screw 4 …"), all holding with the same
 *  measured text, share one row: "Screws 1 to 4, each …". A mate that does not hold always keeps
 *  its own row, so a failure is never folded into a group. */
function groupMates(mates: AssemblyMate[]): { title: string; detail: string; ok: boolean; count: number }[] {
  const rows: { title: string; detail: string; ok: boolean; nums: number[]; head: string; tail: string }[] = [];
  const byKey = new Map<string, number>();
  for (const m of mates) {
    const hit = m.ok ? /^(\D*?)(\d+)(\D.*)?$/.exec(m.title) : null;
    const key = hit ? `${hit[1]}#${hit[3] ?? ""}|${m.detail}` : null;
    const at = key !== null ? byKey.get(key) : undefined;
    if (hit && at !== undefined) {
      rows[at].nums.push(Number(hit[2]));
      continue;
    }
    if (key !== null) byKey.set(key, rows.length);
    rows.push({ title: m.title, detail: m.detail ?? "", ok: m.ok, nums: hit ? [Number(hit[2])] : [], head: hit?.[1] ?? "", tail: hit?.[3] ?? "" });
  }
  return rows.map((r) => {
    if (r.nums.length < 2) return { title: r.title, detail: r.detail, ok: r.ok, count: 1 };
    const n = [...r.nums].sort((a, b) => a - b);
    const run = n.every((v, i) => i === 0 || v === n[i - 1] + 1);
    const list = run ? `${n[0]} to ${n[n.length - 1]}` : `${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`;
    const noun = r.head.trim();
    return { title: `${noun.endsWith("s") ? noun : noun + "s"} ${list}, each${r.tail}`, detail: r.detail, ok: r.ok, count: n.length };
  });
}

function Kind({ k }: { k: Check["kind"] }) {
  const d = KIND[k];
  return <span title={d.tip} className={clsx("rounded px-1.5 py-px text-[11px] font-medium ring-1", d.cls)}>{d.label}</span>;
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="border-t border-white/[0.09] pb-1 pt-2">
      <div className="text-[11px] font-medium text-slate-500">{label}</div>
      <div className="mt-0.5 font-mono text-[15px] text-slate-50">{value}</div>
      {sub && <div className="text-[11px] text-slate-500">{sub}</div>}
    </div>
  );
}

export function FeatureTree() {
  const { build, setRightTab, setHighlight, featureFocus, setFeatureFocus } = useForge();
  const counts = useMemo(() => {
    const m: Record<string, number> = {};
    build?.components.forEach((c) => c.mesh.faces.forEach((f) => { if (f.feature) m[f.feature] = (m[f.feature] || 0) + 1; }));
    return m;
  }, [build]);
  if (!build) return <div className="p-4 text-[13px] text-slate-500">No design yet.</div>;
  const editParams = (params: string[]) => { setRightTab("parameters"); setHighlight(params); setTimeout(() => setHighlight([]), 2500); };
  return (
    <div className="h-full overflow-y-auto px-3 py-3" tabIndex={0} role="region" aria-label="Steps">
      <div className="mb-2 text-[12px] text-slate-500">
        Ordered parametric features. Click a feature to highlight the faces it created in the viewport
        (traced through the build history by the kernel); use <span className="text-slate-400">Edit</span> to jump to its parameters.
      </div>
      <ol className="relative space-y-1 border-l border-white/[0.08] pl-3">
        {build.feature_tree.map((f, i) => {
          const n = counts[f.name] || 0;
          const active = featureFocus === f.name;
          return (
            <li key={i} className="group relative">
              <button data-feature={f.name} disabled={!n && !f.params.length}
                onClick={() => (n ? setFeatureFocus(active ? null : f.name) : editParams(f.params))}
                className={clsx("relative w-full rounded-md px-2 py-1.5 pr-12 text-left",
                  active ? "bg-[#22d3ee]/10 ring-1 ring-[#22d3ee]/40" : "hover:bg-white/[0.04]")}>
                <span className={clsx("absolute -left-[17px] top-3 h-2 w-2 rounded-full ring-2 ring-panel",
                  active ? "bg-[#22d3ee]" : f.enabled ? "bg-slate-300" : "bg-slate-700")} />
                <div className="flex flex-wrap items-center gap-x-2">
                  <span className={clsx("whitespace-nowrap text-[13px]", f.enabled ? "text-slate-200" : "text-slate-500")}>{f.name}</span>
                  <span className="whitespace-nowrap rounded bg-white/5 px-1.5 py-px font-mono text-[11px] text-slate-500">{f.type}</span>
                  {!f.enabled && <span className="flex items-center gap-1 whitespace-nowrap text-[11px] text-slate-500"><CircleDashed size={10} />suppressed</span>}
                </div>
                {f.detail && <div className="font-mono text-[11px] text-slate-500">{f.detail}</div>}
                {n > 0 && <div className={clsx("font-mono text-[11px]", active ? "text-cyan-300" : "text-slate-500")}>{n} face{n === 1 ? "" : "s"}</div>}
              </button>
              {f.params.length > 0 && (
                <button onClick={() => editParams(f.params)} title={`Edit ${f.name} parameters`}
                  className="absolute right-1.5 top-1.5 rounded px-1.5 py-0.5 text-[11px] text-slate-500 hover:bg-white/10 hover:text-slate-200">
                  Edit
                </button>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** ISO 286 hole-basis fits: type "25 H7/g6" and get both sets of limits and the clearance range. */
function FitAdvisor() {
  const [text, setText] = useState("25 H7/g6");
  const [res, setRes] = useState<FitResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const asked = useRef(0);
  const run = () => {
    const mine = ++asked.current, newest = () => mine === asked.current;
    setErr(null);
    api.fit(text).then((r) => { if (newest()) setRes(r); }, (e) => { if (newest()) { setRes(null); setErr(String(e.message || e)); } });
  };
  // mm → µm to 0.1 µm (ISO 286 deviations are whole or half micrometres): 0.019 mm is "19", not "19.0"
  const mag = (v: number) => { const r = Math.round(Math.abs(v) * 10000) / 10; return r.toFixed(Number.isInteger(r) ? 0 : 1); };
  const um = (v: number) => `${v >= 0 ? "+" : "−"}${mag(v)}`;
  const sgn = (v: number) => `${v < 0 && mag(v) !== "0" ? "−" : ""}${mag(v)}`;
  const tone = res?.kind === "clearance" ? "text-emerald-300" : res?.kind === "interference" ? "text-sky-300" : "text-amber-300";
  return (
    <div className="mt-4" data-testid="fit-advisor">
      <div className="mb-1.5 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Shaft and hole fits (ISO 286)</h4><Kind k="rule" /></div>
      <div className="flex gap-1.5">
        <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && run()} aria-label="ISO 286 fit"
          placeholder="25 H7/g6" className="min-w-0 flex-1 rounded-md bg-white/[0.04] px-2 py-1.5 font-mono text-[13px] text-slate-100 ring-1 ring-white/10 focus:outline-none focus:ring-2 focus:ring-accent-soft" />
        <button onClick={run} className="rounded-md bg-white/[0.06] px-2.5 py-1.5 text-[12px] font-medium text-slate-100 ring-1 ring-white/10 hover:bg-white/[0.1]">Look up</button>
      </div>
      {err && <div role="alert" className="mt-1.5 text-[12px] text-red-300" data-testid="fit-error">{err}</div>}
      <div role="status">{res && (
        <div className="mt-1.5 rounded-lg bg-white/[0.025] p-2.5 text-[12px] ring-1 ring-white/[0.06]" data-testid="fit-result">
          <div className="flex items-baseline gap-2"><span className="font-mono text-[13px] text-slate-100">{res.designation}</span>
            <span className={clsx("font-medium capitalize", tone)}>{res.kind} fit</span></div>
          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 font-mono text-[12px] text-slate-300">
            <dt className="font-sans text-slate-500">Hole {res.hole.code}</dt><dd>{res.hole.min_mm.toFixed(3)} to {res.hole.max_mm.toFixed(3)} mm ({um(res.hole.lower_mm)} / {um(res.hole.upper_mm)} µm)</dd>
            <dt className="font-sans text-slate-500">Shaft {res.shaft.code}</dt><dd>{res.shaft.min_mm.toFixed(3)} to {res.shaft.max_mm.toFixed(3)} mm ({um(res.shaft.lower_mm)} / {um(res.shaft.upper_mm)} µm)</dd>
            <dt className="font-sans text-slate-500">{res.kind === "interference" ? "Interference" : "Clearance"}</dt>
            <dd>{res.kind === "interference"
              ? `${sgn(-res.max_clearance_mm)} to ${sgn(-res.min_clearance_mm)} µm`
              : `${sgn(res.min_clearance_mm)} to ${sgn(res.max_clearance_mm)} µm`}</dd>
          </dl>
          {res.use && <div className="mt-1.5 text-slate-400">{res.use.charAt(0).toUpperCase() + res.use.slice(1)}.</div>}
          <div className="mt-1 text-[11px] leading-snug text-slate-500">{res.printing_note}</div>
        </div>
      )}</div>
      {!res && !err && <div className="mt-1 text-[11px] text-slate-500">Hole-basis fits from the ISO 286 tables: sizes 1 to 180 mm, holes H5 to H11, shafts d, e, f, g, h, js, k, m, n, p.</div>}
    </div>
  );
}

export function AnalysisPanel() {
  const { build, units } = useForge();
  if (!build) return <div className="p-4 text-[13px] text-slate-500">No design yet.</div>;
  const a = build.analysis;
  const t = a.totals;
  const order = { fail: 0, warn: 1, pass: 2, info: 3 } as const;
  const checks = [...a.checks].sort((x, y) => order[x.status] - order[y.status]);
  const counts = a.checks.reduce((m, c) => ({ ...m, [c.status]: (m[c.status] || 0) + 1 }), {} as Record<string, number>);
  return (
    <div className="h-full overflow-y-auto px-3 py-3" tabIndex={0} role="region" aria-label="Checks">
      <ReviewCard />
      <div className="mb-2 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Geometry</h4><Kind k="geometric" /></div>
      <div className="grid grid-cols-2 gap-x-4 gap-y-2">
        <div className="col-span-2"><Stat label="Size X × Y × Z" value={t.bbox_size.map((v) => (units === "in" ? v / 25.4 : v).toFixed(units === "in" ? 3 : 2)).join(" × ")} sub={units} /></div>
        <Stat label="Volume" value={fmtVol(t.volume_mm3, units)} sub="exact B-rep" />
        <Stat label="Mass" value={`${t.mass_g.toFixed(2)} g`} sub={a.components.map((c) => `${c.material_name} ${c.density}`).join(" · ") + " g/cm³"} />
        <Stat label="Surface area" value={fmtArea(t.area_mm2, units)} />
        {a.wall_thickness && <Stat label="Min wall (ray-cast)" value={fmtLen(a.wall_thickness.min, units)} sub={units === "in"  /* the same unit as the figure above them */
          ? `p5 ${(a.wall_thickness.p05 / 25.4).toFixed(3)} · median ${(a.wall_thickness.median / 25.4).toFixed(3)}`
          : `p5 ${a.wall_thickness.p05.toFixed(2)} · median ${a.wall_thickness.median.toFixed(2)}`} />}
        {a.min_cylinder_diameter != null && <Stat label="Smallest Ø feature" value={fmtLen(a.min_cylinder_diameter, units)} />}
      </div>

      {a.components.length > 1 && (
        <table className="mt-2 w-full text-[12px]">
          <thead><tr className="text-left text-slate-500"><th className="font-normal">Component</th><th className="font-normal">Material</th><th className="text-right font-normal">Volume</th><th className="text-right font-normal">Mass</th></tr></thead>
          <tbody className="font-mono text-slate-300">
            {a.components.map((c) => (
              <tr key={c.name} className="border-t border-white/5"><td className="py-1 font-sans">{c.name}</td><td className="font-sans text-slate-400">{c.material_name}</td><td className="text-right">{fmtVol(c.volume_mm3, units)}</td><td className="text-right">{c.reference ? "—" : `${c.mass_g.toFixed(2)} g`}</td></tr>
            ))}
          </tbody>
        </table>
      )}

      {a.components.some((c) => c.reference) && (
        <p className="mt-1 text-[11px] leading-snug text-slate-500">
          Purchased parts shown as a mounting envelope (—) have no mass here and are left out of the totals above.
        </p>
      )}

      {build.assembly && (
        <div className="mt-4" data-testid="assembly-report">
          <div className="mb-1.5 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Assembly</h4><Kind k="geometric" /></div>
          {build.assembly.pairs_checked > 0 && (
            <div className={clsx("rounded-lg p-2 text-[12px] ring-1", build.assembly.clashes.length
              ? "bg-red-500/10 text-red-200 ring-red-500/20" : "bg-emerald-500/[0.07] text-emerald-200 ring-emerald-500/20")} data-testid="assembly-interference">
              {build.assembly.clashes.length
                ? <>
                    <div className="font-medium">{build.assembly.clashes.length} overlap{build.assembly.clashes.length === 1 ? "" : "s"} between parts (red in the viewport)</div>
                    <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-red-200/90">
                      {build.assembly.clashes.map((c) => <li key={`${c.a}-${c.b}`}>{c.a} × {c.b}: {c.volume_mm3.toFixed(2)} mm³</li>)}
                    </ul>
                  </>
                : <>No two parts overlap: {build.assembly.pairs_checked} pair{build.assembly.pairs_checked === 1 ? "" : "s"} intersected exactly.</>}
            </div>
          )}
          {build.assembly.mates.length > 0 && (
            <table className="mt-2 w-full text-[12px]" data-testid="assembly-mates">
              <thead><tr className="text-left text-slate-500"><th className="font-normal">Mate</th><th className="font-normal">Measured</th></tr></thead>
              <tbody>
                {groupMates(build.assembly.mates).map((m, i) => (
                  <tr key={i} className="border-t border-white/5 align-top" title={m.count > 1 ? `${m.count} mates, each measured on its own` : undefined}>
                    <td className="py-1 pr-2 text-slate-300"><span className={m.ok ? "text-emerald-400" : "text-red-400"}>{m.ok ? "✓" : "✗"}</span> {m.title}</td>
                    <td className="py-1 text-slate-400">{m.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {Object.keys(a.derived).length > 0 && (
        <>
          <div className="mb-1.5 mt-4 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Derived values</h4><Kind k="estimate" /></div>
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-[12px]">
            {Object.entries(a.derived).map(([k, v]) => (<Fragment key={k}><dt className="text-slate-400">{k}</dt><dd className="text-right font-mono text-slate-200">{v}</dd></Fragment>))}
          </dl>
        </>
      )}

      <div className="mb-1.5 mt-4 flex items-center gap-2">
        <h4 className="text-[12px] font-semibold text-slate-300">Engineering checks</h4>
        <span className="ml-auto flex gap-2 font-mono text-[11px]">
          <span className="text-emerald-400">{counts.pass || 0} pass</span><span className="text-amber-400">{counts.warn || 0} warn</span><span className="text-red-400">{counts.fail || 0} fail</span>
        </span>
      </div>
      <div className="space-y-1.5">
        {checks.map((c) => {
          const S = STATUS[c.status];
          return (
            <div key={c.id} className="rounded-lg bg-white/[0.025] p-2.5 ring-1 ring-white/[0.06]" data-testid={`check-${c.id}`} data-status={c.status}>
              <div className="flex items-center gap-2">
                <S.icon size={13} className={S.cls} />
                <span className="text-[13px] font-medium text-slate-200">{c.title}</span>
                <span className="ml-auto"><Kind k={c.kind} /></span>
              </div>
              {c.plain ? (
                <>
                  <div className="mt-1 pl-5 text-[12px] leading-snug text-slate-200" data-testid={`check-plain-${c.id}`}>{c.plain}</div>
                  <details className="mt-0.5 pl-5" data-testid={`check-details-${c.id}`}>
                    <summary className="cursor-pointer text-[11px] text-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent/60">Details</summary>
                    <div className="mt-1 text-[12px] leading-snug text-slate-400">{c.detail}</div>
                    {c.formula && <div className="mt-1 font-mono text-[11px] text-slate-500">{c.formula}</div>}
                  </details>
                </>
              ) : (
                <>
                  <div className="mt-1 pl-5 text-[12px] leading-snug text-slate-400">{c.detail}</div>
                  {c.formula && <div className="mt-1 pl-5 font-mono text-[11px] text-slate-500">{c.formula}</div>}
                </>
              )}
            </div>
          );
        })}
      </div>
      <FitAdvisor />
      <p className="mt-3 text-[11px] leading-snug text-slate-500">
        FORGE measures geometry exactly and applies documented, simplified formulas; the Strength tab runs a validated
        linear-static finite-element analysis. Neither certifies a part as safe — validate load-bearing parts by test.
      </p>
    </div>
  );
}

function Drawing({ views }: { views: Views }) {
  const uid = useId();
  const order = ["front", "right", "top", "iso"];
  const note = views.front?.note;
  return (
    <>
    <div className="grid grid-cols-2 gap-x-4 gap-y-2">
      {order.map((k) => {
        const v = views[k];
        if (!v) return null;
        const [x0, y0, x1, y1] = v.bounds;
        const w = x1 - x0 || 1, h = y1 - y0 || 1;
        const m = Math.max(w, h);
        const ortho = k !== "iso";
        const pad = m * 0.08, padDim = ortho ? m * 0.2 : pad; // room for dimensions on the left and bottom
        const sw = m / 260;
        const fs = m * 0.055; // dimension text height
        const off = m * 0.09; // dimension line offset from the outline
        const fmt = (d: number) => `${Number(d.toFixed(2))}`;
        const arrow = (x: number, y: number, dx: number, dy: number) =>
          `${x},${y} ${x + dx * fs * 0.6 - dy * fs * 0.22},${y + dy * fs * 0.6 + dx * fs * 0.22} ${x + dx * fs * 0.6 + dy * fs * 0.22},${y + dy * fs * 0.6 - dx * fs * 0.22}`;
        return (
          <div key={k} className="rounded-md bg-[#f6f7f9] p-1">
            <div id={`${uid}-${k}`} className="px-1 text-[12px] font-semibold text-slate-700">{v.label}</div>
            {/* an image named by its label; an orthographic view says its overall size, which it draws as dimensions */}
            {ortho && <span id={`${uid}-${k}-size`} className="sr-only">Overall width {fmt(w)} mm, height {fmt(h)} mm.</span>}
            <svg viewBox={`${x0 - padDim} ${-(y1 + pad)} ${w + pad + padDim} ${h + pad + padDim}`} className="aspect-square w-full"
              role="img" aria-labelledby={`${uid}-${k}`} aria-describedby={ortho ? `${uid}-${k}-size` : undefined}>
              <g transform="scale(1,-1)" fill="none" strokeLinecap="round">
                {v.hidden.map((pl, i) => <polyline key={"h" + i} points={pl.map((p) => p.join(",")).join(" ")} stroke="#9ca3af" strokeWidth={sw * 0.7} strokeDasharray={`${sw * 3} ${sw * 2}`} />)}
                {v.visible.map((pl, i) => <polyline key={"v" + i} points={pl.map((p) => p.join(",")).join(" ")} stroke="#111827" strokeWidth={sw} />)}
                {ortho && (
                  <g stroke="#2563eb" strokeWidth={sw * 0.6} data-testid="drawing-dims">
                    {/* overall width, below the view */}
                    <polyline points={`${x0},${y0 - off * 0.3} ${x0},${y0 - off * 1.25}`} />
                    <polyline points={`${x1},${y0 - off * 0.3} ${x1},${y0 - off * 1.25}`} />
                    <polyline points={`${x0},${y0 - off} ${x1},${y0 - off}`} />
                    <polygon points={arrow(x0, y0 - off, 1, 0)} fill="#2563eb" />
                    <polygon points={arrow(x1, y0 - off, -1, 0)} fill="#2563eb" />
                    {/* overall height, left of the view */}
                    <polyline points={`${x0 - off * 0.3},${y0} ${x0 - off * 1.25},${y0}`} />
                    <polyline points={`${x0 - off * 0.3},${y1} ${x0 - off * 1.25},${y1}`} />
                    <polyline points={`${x0 - off},${y0} ${x0 - off},${y1}`} />
                    <polygon points={arrow(x0 - off, y0, 0, 1)} fill="#2563eb" />
                    <polygon points={arrow(x0 - off, y1, 0, -1)} fill="#2563eb" />
                  </g>
                )}
              </g>
              {ortho && (
                <g fill="#1d4ed8" fontSize={fs} fontFamily="ui-monospace, monospace" textAnchor="middle">
                  <text x={(x0 + x1) / 2} y={-(y0 - off) + fs * 1.15}>{fmt(w)}</text>
                  <text transform={`translate(${x0 - off - fs * 0.45},${-(y0 + y1) / 2}) rotate(-90)`}>{fmt(h)}</text>
                </g>
              )}
            </svg>
          </div>
        );
      })}
    </div>
    {note && <p className="mt-1.5 text-[11px] italic leading-snug text-slate-500">{note}</p>}
    </>
  );
}

/** The blank a sheet-metal part is cut from: outline, holes and the bend line, to scale. */
function FlatPatternCard({ f }: { f: FlatPattern }) {
  const pad = Math.max(f.length, f.width) * 0.12;
  const sw = Math.max(f.length, f.width) / 260;
  const fs = Math.max(f.length, f.width) * 0.05;
  const r = f.hole_diameter / 2;
  const bends = f.bend_xs ?? [f.bend_x], band = f.bend_zone[1] - f.bend_zone[0];      // a U or a Z has two, alike
  return (
    <div data-testid="flat-pattern">
      <div className="mb-1.5 mt-4 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Flat pattern</h4><Kind k="geometric" /></div>
      <svg viewBox={`${-pad} ${-f.width / 2 - pad} ${f.length + 2 * pad} ${f.width + 2 * pad + fs * 1.6}`} className="w-full rounded-lg bg-white/[0.02] ring-1 ring-white/[0.06]"
           role="img" aria-label="Flat pattern of the sheet before bending">
        {bends.map((x) => <rect key={x} x={x - band / 2} y={-f.width / 2} width={band} height={f.width} fill="rgba(255,107,44,0.10)" />)}
        <rect x={0} y={-f.width / 2} width={f.length} height={f.width} fill="none" stroke="#cbd5e1" strokeWidth={sw} />
        {f.holes.map(([x, y], i) => <circle key={i} cx={x} cy={-y} r={r} fill="none" stroke="#cbd5e1" strokeWidth={sw} />)}
        {bends.map((x) => <line key={x} x1={x} y1={-f.width / 2} x2={x} y2={f.width / 2} stroke="#f0692d" strokeWidth={sw} strokeDasharray={`${sw * 5} ${sw * 3}`} />)}
        <text x={f.length / 2} y={f.width / 2 + pad * 0.5 + fs} textAnchor="middle" fontSize={fs} fill="#aca8a0" fontFamily="monospace">{f.length.toFixed(2)} × {f.width.toFixed(2)} mm</text>
      </svg>
      <div className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-2">
        <Stat label="Flat blank" value={`${f.length.toFixed(2)} × ${f.width.toFixed(1)} mm`} sub={`${f.thickness} mm sheet`} />
        <Stat label={bends.length > 1 ? "Bend lines" : "Bend line"} value={`${bends.map((x) => x.toFixed(2)).join(", ")} mm`} sub="from the base flange's end" />
        <Stat label="Bend allowance" value={`${f.bend_allowance.toFixed(3)} mm`} sub={`K = ${f.k_factor}`} />
        <Stat label="Bend deduction" value={`${f.bend_deduction.toFixed(3)} mm`} sub={`${f.angle_deg}° at R${f.inside_radius}`} />
      </div>
      <div className="mt-1 text-[11px] leading-snug text-slate-500">
        {bends.length > 1 ? "The orange bands are the material that forms the bends; the dashed lines are" : "The orange band is the material that forms the bend; the dashed line is"} where the press brake&apos;s punch goes. Export → DXF flat pattern
        gives this as a cutting file (layers CUT and BEND). The K-factor depends on the shop&apos;s tooling: ask for theirs.
      </div>
    </div>
  );
}

export function ManufacturePanel() {
  const { build, units } = useForge();
  const [views, setViews] = useState<Views | null>(null);
  const [vErr, setVErr] = useState<string | null>(null);
  useEffect(() => {
    if (!build) return;
    let live = true;
    setViews(null); setVErr(null);
    api.drawing(build.spec).then((v) => live && setViews(v)).catch((e) => live && setVErr(String(e.message || e)));
    return () => { live = false; };
  }, [build?.spec_hash]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!build) return <div className="p-4 text-[13px] text-slate-500">No design yet.</div>;
  const a = build.analysis;
  const best = a.orientations[0];
  return (
    <div className="h-full overflow-y-auto px-3 py-3" tabIndex={0} role="region" aria-label="Print">
      {!build.flat_pattern && (
        <>
      <div className="mb-1.5 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Print orientation</h4><Kind k="geometric" /></div>
      <div className="rounded-lg bg-emerald-500/[0.06] p-2.5 text-[13px] text-slate-200 ring-1 ring-emerald-500/20">
        Recommended: <span className="font-semibold text-emerald-300">{best.orientation}</span>
        <div className="text-pretty text-[12px] text-slate-400">{best.overhang_area.toFixed(0)} mm² overhang &gt; 45° · {best.contact_area.toFixed(0)} mm² bed contact · {fmtLen(best.height, units, 1)} tall</div>
      </div>
      <table className="mt-2 w-full text-[12px]">
        <thead><tr className="text-left text-slate-500"><th className="font-normal">Up axis</th><th className="text-right font-normal">Overhang</th><th className="text-right font-normal">Contact</th><th className="text-right font-normal">Height</th></tr></thead>
        <tbody className="font-mono text-slate-300">
          {a.orientations.map((o, i) => (
            <tr key={o.orientation} className={clsx("border-t border-white/5", i === 0 && "text-emerald-300")}>
              <td className="py-1 font-sans">{o.orientation}{!o.stable && <span className="ml-1 text-[11px] text-amber-400">unstable</span>}</td>
              <td className="text-right">{o.overhang_area.toFixed(0)} mm²</td><td className="text-right">{o.contact_area.toFixed(0)} mm²</td><td className="text-right">{units === "in" ? (o.height / 25.4).toFixed(2) : o.height.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
        </>
      )}

      {a.fdm && (
        <>
          <div className="mb-1.5 mt-4 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Material usage (FDM)</h4><Kind k="estimate" /></div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2">
            <Stat label="Filament" value={`${a.fdm.filament_length_m.toFixed(2)} m`} sub="Ø1.75 mm" />
            <Stat label="Printed mass" value={`${a.fdm.filament_mass_g.toFixed(1)} g`} sub={`vs ${a.components[0].mass_g.toFixed(1)} g solid`} />
          </div>
          <div className="mt-1 text-[11px] text-slate-500">{a.fdm.assumptions}</div>
          <div className="font-mono text-[11px] text-slate-500">{a.fdm.formula}</div>
        </>
      )}
      {a.cnc && (
        <>
          <div className="mb-1.5 mt-4 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Machining stock</h4><Kind k="estimate" /></div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2">
            <Stat label="Stock mass" value={`${a.cnc.stock_mass_g.toFixed(0)} g`} />
            <Stat label="Material removed" value={`${a.cnc.removal_pct.toFixed(0)} %`} />
          </div>
          <div className="mt-1 text-[11px] text-slate-500">{a.cnc.assumptions}</div>
        </>
      )}

      {build.flat_pattern && <FlatPatternCard f={build.flat_pattern} />}

      <div className="mb-1.5 mt-4 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Bill of materials</h4></div>
      <table className="w-full text-[12px]">
        <thead><tr className="text-left text-slate-500"><th className="pr-2 font-normal">#</th><th className="pr-2 font-normal">Part</th><th className="pr-2 font-normal">Qty</th><th className="pr-2 font-normal">Material</th><th className="text-right font-normal">Mass</th></tr></thead>
        <tbody className="text-slate-300">
          {(build.bom ?? a.components.map((c, i) => ({ item: i + 1, part: c.name, qty: c.quantity, material: c.material_name,
                                                      mass_g: c.mass_g, process: "" }))).map((r) => (
            <tr key={r.item} className="border-t border-white/5">
              <td className="py-1 pr-2 align-top text-slate-500">{r.item}</td><td className="py-1 pr-2">{r.part}</td><td className="pr-2 align-top">{r.qty}</td>
              <td className={clsx("pr-2 align-top", r.process === "buy" || r.process === "Purchased" ? "text-sky-300/80" : "text-slate-400")}>{r.process === "buy" || r.process === "Purchased" ? "buy" : r.material}</td>
              <td className="whitespace-nowrap text-right align-top font-mono">{typeof r.mass_g === "number" ? `${r.mass_g.toFixed(2)} g` : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-1 text-[11px] text-slate-500">Purchased hardware is inferred from the design (e.g. bearing size, set-screw count); the same rows are in the BOM CSV and PDF.</div>

      <div className="mb-1.5 mt-4 flex items-center gap-2"><h4 className="text-[12px] font-semibold text-slate-300">Drawing views (HLR)</h4><Kind k="geometric" /></div>
      {views ? <Drawing views={views} /> : vErr ? <div role="alert" className="text-[12px] text-red-300">{vErr}</div> : <div role="status" className="text-[12px] text-slate-500">Computing hidden-line projections…</div>}
    </div>
  );
}
