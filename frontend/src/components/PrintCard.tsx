"use client";
import { AlertTriangle, Download, Loader2, Printer, X } from "lucide-react";
import { useRef, useState } from "react";
import { saveExport } from "@/lib/download";
import { useForge } from "@/lib/store";
import type { Check } from "@/lib/types";

/** The checks whose subject is printing: walls and small features against a nozzle, the way up, printed threads. */
const PRINT_CHECK = /^(wall_raycast|min_radius|orientation|web_print|pitch|thread_\d+)$/;
/** A bolt's or standoff's "pitch" is whether its thread prints; a pulley's is its belt's geometry, a fact with nothing to pass. */
const isPrintCheck = (c: Check) => PRINT_CHECK.test(c.id) && !(c.id === "pitch" && c.status === "info");
const KEY = "forge.printcard";
/** What the checks that were run looked at, and no other: a part without round features has no small-feature check. */
const names = (checks: Check[]) => [...new Set(checks.map((c) => c.id === "wall_raycast" ? "walls" : c.id === "min_radius" ? "small features" :
  c.id === "orientation" ? "overhang" : c.id === "web_print" ? "the wheel's web" : "threads"))].join(", ");

/** "+Z up (as modelled)" in plain words, with the axis kept beside it. */
function wayUp(label: string): string {
  const axis = label.split(" (")[0];
  return `${axis.startsWith("+Z") ? "As drawn" : axis.startsWith("−Z") ? "Turned over" : "On its side"} (${axis})`;
}

/** After a part is built: how to print it. Every figure is one the build already carries (the same ones
 *  the Print tab and the checks show); nothing is worked out here. Shown only for one made part in a
 *  material that is printed: not sheet metal, not a metal, not an assembly. It waits, showing nothing,
 *  while a build is under way or before the figures are there. */
export function PrintCard() {
  const { project, build, busy } = useForge();
  const [shut, setShut] = useState(() => {
    try { return typeof window !== "undefined" && window.sessionStorage.getItem(KEY) === "shut"; }
    catch { return false; }
  });
  const moveFocus = useRef(false);
  const toggle = (button: HTMLButtonElement | null) => {
    if (button && moveFocus.current) {
      moveFocus.current = false;
      button.focus();
    }
  };
  const [file, setFile] = useState<{ busy?: boolean; said?: string; error?: string }>({});
  const a = build?.analysis;
  const best = a?.orientations?.[0];
  const made = a?.components.filter((c) => !c.purchased && !c.reference) ?? [];
  if (!project || !build || !a || !a.fdm || !best || build.flat_pattern || made.length !== 1 || a.components.length !== 1 || busy) return null;
  const vid = project.head_version_id;
  const set = (v: boolean) => {
    moveFocus.current = true;
    setShut(v);
    try { window.sessionStorage.setItem(KEY, v ? "shut" : "open"); } catch { /* private mode: not remembered */ }
  };
  if (shut) {
    return (
      <button ref={toggle} onClick={() => set(false)} data-testid="print-card-open"
        className="flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] text-slate-300 ring-1 ring-white/10 hover:bg-white/[0.06]">
        <Printer size={12} />How to print it
      </button>
    );
  }
  const checks = a.checks.filter(isPrintCheck);
  const open = checks.filter((c) => c.status !== "pass");
  const said = (c: Check) => c.plain ?? `${c.title}: ${c.detail}`;
  async function stl() {
    if (!project || !vid) return;
    setFile({ busy: true });
    try {
      const v = await saveExport(project.id, vid, "stl");
      setFile({ said: !v ? "The STL file is downloading." : v.ok
        ? `The STL file is downloading. FORGE read it back first: ${v.watertight ? "watertight" : "not watertight"}${typeof v.triangles === "number" ? `, ${v.triangles.toLocaleString()} triangles` : ""}.`
        : "The STL file is downloading, but it did not pass FORGE's read-back check." });
    } catch (e) {
      setFile({ error: e instanceof Error ? e.message : String(e) });
    }
  }
  return (
    <section aria-label="How to print it" data-testid="print-card" className="rounded-lg bg-white/[0.03] p-2.5 text-[12px] ring-1 ring-white/[0.08]">
      <div className="flex items-center gap-2">
        <Printer size={13} className="shrink-0 text-slate-400" />
        <h3 className="text-[12px] font-semibold text-slate-200">How to print it</h3>
        <button ref={toggle} onClick={() => set(true)} aria-label="Close the print card" data-testid="print-card-close"
          className="hit-44 ml-auto grid h-6 w-6 place-items-center rounded-md text-slate-400 hover:bg-white/5 hover:text-slate-100"><X size={13} /></button>
      </div>
      <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 leading-snug">
        <dt className="text-slate-500">Way up</dt>
        <dd className="text-slate-200" data-testid="print-card-way">{wayUp(best.orientation)}{!best.stable && ": little to stand on, so use a brim or supports"}</dd>
        <dt className="text-slate-500">Material</dt>
        <dd className="text-slate-200" data-testid="print-card-material">{made[0].material_name}</dd>
        <dt className="text-slate-500">Filament</dt>
        <dd className="text-slate-200" data-testid="print-card-filament">
          about {a.fdm.filament_mass_g.toFixed(1)} g ({a.fdm.filament_length_m.toFixed(2)} m)
          <span className="text-slate-500">, an estimate: {a.fdm.assumptions}</span>
        </dd>
        <dt className="text-slate-500">Checks</dt>
        <dd className="text-slate-200" data-testid="print-card-checks">
          {checks.length === 0 ? <span className="text-slate-400">No print check was run on this part.</span>
            : open.length === 0 ? checks.length === 1 ? `The print check that was run passes (${names(checks)}).` : `All ${checks.length} print checks pass (${names(checks)}).`
            : (
              <ul className="space-y-0.5">
                {open.map((c) => (
                  <li key={c.id} className="flex gap-1.5">
                    <AlertTriangle size={11} aria-hidden className={`mt-0.5 shrink-0 ${c.status === "fail" ? "text-red-400" : c.status === "warn" ? "text-amber-400" : "text-sky-400"}`} />
                    <span><span className="font-medium">{c.status === "fail" ? "Fail" : c.status === "warn" ? "Warning" : "Note"}:</span> {said(c)}</span>
                  </li>
                ))}
                {open.length < checks.length && <li className="text-slate-400">{checks.length - open.length === 1 ? "The other print check passes." : `The other ${checks.length - open.length} print checks pass.`}</li>}
              </ul>
            )}
        </dd>
      </dl>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <button onClick={stl} disabled={!!file.busy || !vid} data-testid="print-card-stl"
          className="flex items-center gap-1.5 rounded-md bg-accent px-2.5 py-1 text-[12px] font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-50">
          {file.busy ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />}STL
        </button>
        <button onClick={() => useForge.getState().setRightTab("manufacture")} className="text-[11px] text-accent underline-offset-2 hover:underline">More in Print</button>
        {file.said && <span role="status" className="text-[11px] text-slate-400" data-testid="print-card-said">{file.said}</span>}
        {file.error && <span role="alert" className="text-[11px] text-red-300">{file.error}</span>}
      </div>
    </section>
  );
}
