"use client";
import clsx from "clsx";
import { useState } from "react";
import { fmtArea, fmtLen, useForge } from "@/lib/store";
import type { BuildComponent, FaceInfo } from "@/lib/types";

/** "Upright holes: cylinder Ø 4.30 mm at 2.0, 15.0, 13.0 (#11)" */
function faceName(f: FaceInfo, units: "mm" | "in") {
  const size = f.radius != null ? `Ø ${fmtLen(f.radius * 2, units)}` : fmtArea(f.area, units);
  const at = f.center.map((v) => (units === "in" ? (v / 25.4).toFixed(2) : v.toFixed(1))).join(", ");
  return `${f.feature ? `${f.feature}: ` : ""}${f.type.toLowerCase()} ${size} at ${at} (#${f.id})`;
}

/** The faces of the model as a list: what a click in the 3D view does, for people who don't use a pointer.
 *  Choosing one highlights it in the view; `action` says what the button does with it. */
export function FacePicker({ components, action, onPick, className }: {
  components: BuildComponent[]; action?: (component: string, faceId: number) => string; onPick?: (component: string, faceId: number) => void; className?: string;
}) {
  const { units, select, selection } = useForge();
  const [picked, setPicked] = useState("");
  const [ci, fi] = picked.split(":").map(Number);
  const comp = picked ? components[ci] : undefined;
  // a list choice from before a rebuild may not exist any more
  const face = comp?.mesh.faces[fi];
  const options = (c: BuildComponent, i: number) => c.mesh.faces.map((f, k) => <option key={k} value={`${i}:${k}`}>{faceName(f, units)}</option>);
  return (
    <div className={clsx("flex items-center gap-1.5", className)}>
      <select aria-label="Face" value={face ? picked : ""}
        onChange={(e) => {
          setPicked(e.target.value);
          const [c, f] = e.target.value.split(":").map(Number);
          select(e.target.value ? { component: components[c].name, faceId: f } : null);
        }}
        className="min-w-0 flex-1 rounded-md bg-ground px-1.5 py-1 text-[12px] text-slate-100 outline-none ring-1 ring-white/10 focus-visible:ring-2 focus-visible:ring-accent-soft">
        <option value="">Or choose a face from a list</option>
        {components.length > 1 ? components.map((c, i) => <optgroup key={c.name} label={c.name}>{options(c, i)}</optgroup>) : components.map(options)}
      </select>
      {action && (
        <button disabled={!face} className="shrink-0 rounded-md bg-white/[0.06] px-2 py-1 text-[12px] text-slate-100 ring-1 ring-white/10 hover:bg-white/[0.1] disabled:opacity-40"
          onClick={() => {
            if (!face || !comp) return;
            onPick?.(comp.name, fi);
            if (selection) select(null);   // the mark it gets now shows where it is
          }}>{face && comp ? action(comp.name, fi) : action("", -1)}</button>
      )}
    </div>
  );
}
