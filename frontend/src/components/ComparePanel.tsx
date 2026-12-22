"use client";
import { GitCompare, Loader2, X } from "lucide-react";
import { useMemo } from "react";
import clsx from "clsx";
import { fmtLen, fmtVol, useForge } from "@/lib/store";
import type { ParamValue } from "@/lib/types";

function fv(v: ParamValue | undefined) {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(+v.toFixed(3));
  if (typeof v === "boolean") return v ? "on" : "off";
  return String(v ?? "—").replace(/_/g, " ");
}

/** Equal up to the kernel's own noise (a box measured 13.0000002 → 13.0000003 mm is unchanged). */
const same = (a: number, b: number) => Math.abs(b - a) <= 1e-6 * Math.max(1, Math.abs(a));

function Delta({ a, b, fmt }: { a: number; b: number; fmt: (n: number) => string }) {
  const d = b - a;
  const pct = a ? (d / a) * 100 : 0;
  return (
    <span className="font-mono">
      {fmt(a)} → {fmt(b)}{" "}
      <span className={clsx(Math.abs(pct) < 0.05 ? "text-slate-500" : d > 0 ? "text-amber-300" : "text-emerald-300")}>
        {same(a, b) ? "(no change)" : Math.abs(pct) < 0.05 ? `(${d > 0 ? "+" : "−"}<0.1 %)` : `(${d > 0 ? "+" : "−"}${Math.abs(pct).toFixed(1)} %)`}
      </span>
    </span>
  );
}

/** Side-by-side comparison of an earlier version (blue ghost in the viewport) with the current head. */
export default function ComparePanel() {
  const { compare, build, project, templates, units, endCompare, setHead } = useForge();
  const head = project?.versions.find((v) => v.id === project.head_version_id);
  const rows = useMemo(() => {
    if (!compare?.build || !build) return [];
    const a = compare.build.spec, b = build.spec;
    if (a.template !== b.template) return [{ label: "Template", from: a.template, to: b.template, unit: "" }];
    const tpl = templates.find((t) => t.id === b.template);
    const out: { label: string; from: ParamValue; to: ParamValue; unit: string }[] = [];
    if (a.material !== b.material) out.push({ label: "Material", from: a.material, to: b.material, unit: "" });
    tpl?.params.forEach((p) => {
      if (a.params[p.name] !== b.params[p.name]) out.push({ label: p.label, from: a.params[p.name], to: b.params[p.name], unit: p.unit });
    });
    if (JSON.stringify(a.features) !== JSON.stringify(b.features)) out.push({ label: "Features", from: a.features.length, to: b.features.length, unit: "ops" });
    return out;
  }, [compare, build, templates]);
  if (!compare) return null;
  const A = compare.build?.analysis.totals, B = build?.analysis.totals;

  return (
    <div className="pointer-events-auto absolute bottom-10 left-1/2 z-20 w-[min(520px,92%)] -translate-x-1/2 rounded-lg border border-sky-400/25 bg-raised p-3 shadow-2xl">
      <div className="mb-2 flex items-center gap-2 text-[13px]">
        <GitCompare size={14} className="text-sky-300" />
        <span className="font-semibold text-slate-100">
          <span className="text-sky-300">v{compare.number}</span> (ghost) vs <span className="text-accent-soft">v{head?.number}</span> (current)
        </span>
        <button onClick={() => setHead(compare.versionId)} className="ml-auto rounded px-2 py-0.5 text-[12px] text-sky-300 hover:bg-sky-400/10">Open v{compare.number}</button>
        <button onClick={endCompare} className="text-slate-500 hover:text-slate-200" title="Close comparison" aria-label="Close comparison"><X size={14} /></button>
      </div>
      {compare.loading || !A || !B ? (
        <div role="status" className="flex items-center gap-2 text-[12px] text-slate-400"><Loader2 size={12} className="animate-spin" />Rebuilding v{compare.number} for comparison…</div>
      ) : (
        <>
          <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[12px]">
            <span className="text-slate-500">Volume</span><Delta a={A.volume_mm3} b={B.volume_mm3} fmt={(n) => fmtVol(n, units)} />
            <span className="text-slate-500">Mass</span><Delta a={A.mass_g} b={B.mass_g} fmt={(n) => `${n.toFixed(2)} g`} />
            {(["X", "Y", "Z"] as const).map((ax, i) => (!same(A.bbox_size[i], B.bbox_size[i]) || i === 2) && (
              <span key={ax} className="contents"><span className="text-slate-500">Size {ax}</span><Delta a={A.bbox_size[i]} b={B.bbox_size[i]} fmt={(n) => fmtLen(n, units, 2)} /></span>
            ))}
          </div>
          <div className="mt-2 max-h-32 overflow-y-auto border-t border-white/[0.06] pt-2">
            {rows.length === 0 ? <div className="text-[12px] text-slate-500">Parameters are identical.</div> : (
              <table className="w-full text-[12px]">
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.label}>
                      <td className="py-0.5 text-slate-400">{r.label}</td>
                      <td className="text-right font-mono text-sky-300">{fv(r.from)}</td>
                      <td className="px-1.5 text-center text-slate-600">→</td>
                      <td className="font-mono text-accent-soft">{fv(r.to)} <span className="text-slate-500">{r.unit}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </div>
  );
}
