"use client";
import { useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import { useForge } from "@/lib/store";
import type { ParamDef, ParamValue, Spec } from "@/lib/types";
import { inSentence } from "@/lib/format";
import { paramApplies } from "@/lib/paramApplies";
import { ReviewStrip } from "./Review";

/** Enum ids as people write them: thread sizes become "M8×1" and "1/4-20 UNC", the rest lose their underscores. */
function optionLabel(o: string) {
  const inch = /^(\d+\/\d+)_(\d+)_(un[cf])$/.exec(o);
  if (inch) return `${inch[1]}-${inch[2]} ${inch[3].toUpperCase()}`;
  if (/^m\d+(\.\d+)?(x\d+(\.\d+)?)?$/.test(o)) return o.toUpperCase().replace("X", "×");
  return o.replace(/_/g, " ");
}

function NumberField({ def, value, onCommit, units, glow }: { def: ParamDef; value: number; onCommit: (v: number) => void; units: "mm" | "in"; glow: boolean }) {
  const isLen = def.unit === "mm" && units === "in";
  const shown = isLen ? value / 25.4 : value;
  const fmt = (v: number) => (def.kind === "int" ? String(Math.round(v)) : String(+v.toFixed(isLen ? 4 : 3)));
  const [txt, setTxt] = useState(fmt(shown));
  const error = useForge((s) => s.error);
  // revert to the last valid value when the model changes or a commit is rejected
  useEffect(() => setTxt(fmt(shown)), [shown, error]); // eslint-disable-line react-hooks/exhaustive-deps
  const commit = () => {
    const n = Number(txt);
    if (!Number.isFinite(n)) { setTxt(fmt(shown)); return; }
    const mm = isLen ? n * 25.4 : n;
    if (Math.abs(mm - value) > 1e-9) onCommit(def.kind === "int" ? Math.round(mm) : +mm.toFixed(4));
  };
  const lo = def.min != null ? (isLen ? def.min / 25.4 : def.min) : undefined;
  const hi = def.max != null ? (isLen ? def.max / 25.4 : def.max) : undefined;
  return (
    <div className={clsx("flex items-center rounded-md bg-ground ring-1 transition", "focus-within:ring-2 focus-within:ring-accent-soft", glow ? "ring-accent/70" : "ring-white/[0.08]")}>
      <input value={txt} onChange={(e) => setTxt(e.target.value)} onBlur={commit} inputMode="decimal" aria-label={def.label}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "ArrowUp" || e.key === "ArrowDown") {
            e.preventDefault();
            const step = (def.kind === "int" ? 1 : isLen ? 0.01 : 0.5) * (e.shiftKey ? 10 : 1) * (e.key === "ArrowUp" ? 1 : -1);
            const n = Number(txt) + step;
            const mm = isLen ? n * 25.4 : n;
            setTxt(fmt(n));
            onCommit(def.kind === "int" ? Math.round(mm) : +mm.toFixed(4));
          }
        }}
        title={`${def.description}${lo != null ? ` · range ${+lo.toFixed(3)}–${+hi!.toFixed(3)}` : ""}`}
        className="w-full min-w-0 bg-transparent px-2 py-1 text-right font-mono text-[13px] text-slate-100 outline-none" />
      {def.unit && <span className="pr-2 text-[11px] text-slate-500">{isLen ? "in" : def.unit}</span>}
    </div>
  );
}

export default function Parameters() {
  const { build, templates, materials, commitSpec, resizeEveryday, units, error, busy, highlightParams } = useForge();
  const tpl = useMemo(() => templates.find((t) => t.id === build?.spec.template), [templates, build?.spec.template]);
  const [featText, setFeatText] = useState("");
  useEffect(() => setFeatText(JSON.stringify(build?.spec.features || [], null, 1)), [build?.spec_hash]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!build || !tpl) return <div className="p-4 text-[13px] text-slate-500">No design yet.</div>;
  const spec = build.spec;

  const commit = (patch: Partial<Spec>, msg: string) => {
    commitSpec({ ...spec, ...patch, params: { ...spec.params, ...(patch.params || {}) } }, msg);
  };
  const setParam = (def: ParamDef, v: ParamValue) => {
    const pretty = typeof v === "number" ? `${+v.toFixed(3)}${def.unit ? " " + def.unit : ""}` : String(v).replace(/_/g, " ").replace(/^m(?=\d)/, "M");
    commit({ params: { [def.name]: v } }, `Set ${inSentence(def.label)} to ${pretty}`);
  };

  // An everyday object (a phone stand, a hook, a knob) is a Custom Part whose shape comes from a recipe: its own sizes are
  // listed, and the recipe rebuilds it. The Custom Part's box sizes mean nothing for it and are left out.
  const recipe = build.recipe ?? null;
  const setSize = (def: ParamDef, v: number) =>
    resizeEveryday({ [def.name]: v }, `Set ${inSentence(def.label)} to ${+v.toFixed(3)}${def.unit === "°" ? "°" : " " + def.unit}`);

  const groups: Record<string, ParamDef[]> = {};
  if (!recipe) tpl.params.filter((p) => paramApplies(tpl.id, spec.params, p.name)).forEach((p) => { (groups[p.group] ||= []).push(p); });

  return (
    <div className="h-full overflow-y-auto px-3 py-3">
      <div className="mb-3 rounded-lg bg-white/[0.03] p-2.5 ring-1 ring-white/[0.06]">
        <div className="text-[12px] font-semibold text-slate-300">Template</div>
        <div className="text-[13px] font-medium text-slate-100">{recipe ? `${recipe.name} (a ${tpl.name})` : tpl.name}</div>
        <div className="mt-0.5 text-[12px] leading-snug text-slate-500">
          {recipe ? "Made by one of FORGE's fixed recipes for everyday objects. Change a size below and the recipe rebuilds the part." : tpl.description}
        </div>
      </div>
      {/* design review: an edit here that trips a check says so here, with its fix */}
      <ReviewStrip />

      {error && error.errors.length > 0 && (
        <div role="alert" className="mb-3 rounded-lg bg-red-500/[0.08] p-2.5 text-[12px] text-red-300 ring-1 ring-red-500/20">
          <div className="mb-1 font-semibold">{error.message}</div>
          <ul className="list-disc space-y-0.5 pl-4">{error.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>
          <div className="mt-1 text-[11px] text-red-300/70">The previous valid geometry is kept.</div>
        </div>
      )}

      <div className="mb-3">
        <label htmlFor="param-material" className="mb-1 block text-[12px] font-semibold text-slate-300">Material</label>
        <select id="param-material" value={spec.material} disabled={!!busy}
          onChange={(e) => commit({ material: e.target.value }, `Changed material to ${materials.find((m) => m.id === e.target.value)?.name}`)}
          className="w-full rounded-md bg-ground px-2 py-1.5 text-[13px] text-slate-100 ring-1 ring-white/[0.08] outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
          {materials.map((m) => <option key={m.id} value={m.id}>{m.name} — {m.density} g/cm³ ({m.process})</option>)}
        </select>
      </div>

      {recipe && (
        <section className="mb-4" data-testid="recipe-sizes">
          <h4 className="mb-1.5 text-[12px] font-semibold text-slate-300">Sizes</h4>
          <div className="space-y-1">
            {recipe.params.map((d) => (
              <div key={d.name} className="grid grid-cols-[1fr_118px] items-center gap-2">
                <span className="truncate text-[13px] text-slate-300" title={d.description}>{d.label}</span>
                <NumberField def={d} value={Number(recipe.values[d.name])} units={units} glow={false} onCommit={(n) => { if (!busy) void setSize(d, n); }} />
              </div>
            ))}
          </div>
        </section>
      )}

      {Object.entries(groups).map(([g, defs]) => (
        <section key={g} className="mb-4">
          <h4 className="mb-1.5 text-[12px] font-semibold text-slate-300">{g}</h4>
          <div className="space-y-1">
            {defs.map((d) => {
              const v = spec.params[d.name];
              const glow = highlightParams.includes(d.name);
              return (
                <div key={d.name} className="grid grid-cols-[1fr_118px] items-center gap-2">
                  <label htmlFor={`param-${d.name}`} className={clsx("truncate text-[13px]", glow ? "text-accent-soft" : "text-slate-300")} title={d.description}>{d.label}</label>
                  {d.kind === "bool" ? (
                    <button disabled={!!busy} onClick={() => setParam(d, !v)} id={`param-${d.name}`} role="switch" aria-checked={!!v} aria-label={d.label}
                      className={clsx("relative ml-auto h-5 w-9 before:absolute before:-inset-x-1.5 before:-inset-y-1 before:content-[''] rounded-full transition", v ? "bg-accent" : "bg-white/10", glow && "ring-2 ring-accent/40")}>
                      <span className={clsx("absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all", v ? "left-[18px]" : "left-0.5")} />
                    </button>
                  ) : d.kind === "enum" ? (
                    <select id={`param-${d.name}`} value={String(v)} disabled={!!busy} onChange={(e) => setParam(d, e.target.value)}
                      className={clsx("w-full rounded-md bg-ground px-1.5 py-1 text-[13px] text-slate-100 outline-none focus-visible:ring-2 focus-visible:ring-accent-soft ring-1", glow ? "ring-accent/70" : "ring-white/[0.08]")}>
                      {d.options.map((o) => <option key={o} value={o}>{optionLabel(o)}</option>)}
                    </select>
                  ) : (
                    <NumberField def={d} value={Number(v)} units={units} glow={glow} onCommit={(n) => setParam(d, n)} />
                  )}
                </div>
              );
            })}
          </div>
        </section>
      ))}

      {tpl.id === "custom" && (
        <section className="mb-4">
          <h4 className="mb-1.5 text-[12px] font-semibold text-slate-300">Features (JSON, validated)</h4>
          <textarea value={featText} onChange={(e) => setFeatText(e.target.value)} rows={8} aria-label="Features JSON"
            className="w-full rounded-md bg-ground p-2 font-mono text-[12px] text-slate-200 outline-none ring-1 ring-white/[0.08] focus-visible:ring-2 focus-visible:ring-accent-soft" />
          <button className="mt-1 rounded-md bg-white/10 px-2.5 py-1 text-[12px] text-slate-200 hover:bg-white/15"
            onClick={() => { try { commit({ features: JSON.parse(featText) }, "Edited features"); } catch { alert("Features must be valid JSON"); } }}>
            Apply features
          </button>
        </section>
      )}
    </div>
  );
}
