"use client";
import {
  Box, Boxes, Eye, EyeOff, Grid3x3, Hand, Layers, MousePointer2, Ruler, Scan, Scissors, ShieldAlert,
  SquareDashed, Move3d, Pause, Play, ChevronDown,
} from "lucide-react";
import { useState } from "react";
import clsx from "clsx";
import { FacePicker } from "./FacePicker";
import { fmtArea, fmtLen, useForge, type CameraPreset } from "@/lib/store";

function IconBtn({ active, onClick, title, children }: { active?: boolean; onClick: () => void; title: string; children: React.ReactNode }) {
  return (
    <button onClick={onClick} title={title} aria-label={title} aria-pressed={active}
      className={clsx("grid h-8 min-h-6 w-8 place-items-center rounded-md transition-colors",
        active ? "bg-white/[0.12] text-slate-50" : "text-slate-500 hover:bg-white/5 hover:text-slate-100")}>
      {children}
    </button>
  );
}

export default function ViewportHud() {
  const { build, view, setView, tool, setTool, requestView, selection, units, hidden, toggleHidden, measure, addMeasure, clearMeasure, busy, featureFocus, setFeatureFocus, setRightTab, imp, setImport, project } = useForge();
  // on a phone the components list would cover most of the model: start it folded there
  const [compsOpen, setCompsOpen] = useState(() => typeof window === "undefined" || window.matchMedia("(min-width: 640px)").matches);
  if (!build) return null;
  const face = selection ? build.components.find((c) => c.name === selection.component)?.mesh.faces[selection.faceId] : null;
  const presets: { id: CameraPreset; label: string }[] = [
    { id: "iso", label: "Iso" }, { id: "front", label: "Front" }, { id: "top", label: "Top" }, { id: "right", label: "Right" },
  ];

  return (
    <>
      {/* tools */}
      <div data-testid="view-tools" className="pointer-events-auto absolute left-2 top-2 z-30 flex max-h-[calc(100%-1rem)] flex-col gap-1 overflow-y-auto rounded-lg sm:left-3 sm:top-3 border border-white/[0.07] bg-raised p-1 shadow-xl">
        <IconBtn title="Orbit / pan / zoom (O)" active={tool === "orbit"} onClick={() => setTool("orbit")}><Hand size={15} /></IconBtn>
        <IconBtn title="Select face (S)" active={tool === "select"} onClick={() => setTool("select")}><MousePointer2 size={15} /></IconBtn>
        <IconBtn title="Measure distance (M)" active={tool === "measure"} onClick={() => setTool("measure")}><Ruler size={15} /></IconBtn>
        <div className="mx-1 my-0.5 h-px bg-white/10" />
        <IconBtn title="Grid" active={view.grid} onClick={() => setView({ grid: !view.grid })}><Grid3x3 size={15} /></IconBtn>
        <IconBtn title="Feature edges" active={view.edges} onClick={() => setView({ edges: !view.edges })}><SquareDashed size={15} /></IconBtn>
        <IconBtn title="X-ray" active={view.xray} onClick={() => setView({ xray: !view.xray })}><Scan size={15} /></IconBtn>
        <IconBtn title="Wireframe" active={view.wireframe} onClick={() => setView({ wireframe: !view.wireframe })}><Box size={15} /></IconBtn>
        <IconBtn title="Section plane (Z)" active={view.section} onClick={() => setView({ section: !view.section })}><Scissors size={15} /></IconBtn>
        <IconBtn title="Overall dimensions" active={view.dims} onClick={() => setView({ dims: !view.dims })}><Move3d size={15} /></IconBtn>
        <IconBtn title="Thinnest-wall locations (ray-cast)" active={view.thinWalls} onClick={() => setView({ thinWalls: !view.thinWalls })}><ShieldAlert size={15} /></IconBtn>
        <IconBtn title="Axes gizmo" active={view.axes} onClick={() => setView({ axes: !view.axes })}><Layers size={15} /></IconBtn>
      </div>

      {/* imported reference part */}
      {imp.reference && imp.reference.projectId === project?.id && (
        <div className="pointer-events-auto absolute bottom-[4.5rem] left-1/2 z-20 flex -translate-x-1/2 items-center gap-2 whitespace-nowrap rounded-lg border border-white/[0.07] bg-raised px-2.5 py-1 text-[12px] text-slate-300 shadow-xl max-sm:bottom-2 max-sm:left-14 max-sm:right-2 max-sm:translate-x-0" data-testid="reference-toggle">
          <label className="flex min-w-0 cursor-pointer items-center gap-1.5">
            <input type="checkbox" checked={imp.showReference} onChange={(e) => setImport({ showReference: e.target.checked })} />
            <span className="truncate">Show the imported part ({imp.reference.name})</span>
          </label>
        </div>
      )}

      {/* exploded view */}
      {build.explode && build.explode.length > 0 && (
        <div className="pointer-events-auto absolute bottom-[4.5rem] left-1/2 flex -translate-x-1/2 items-center gap-2 whitespace-nowrap rounded-lg border border-white/[0.07] bg-raised px-2.5 py-1 text-[12px] text-slate-300 shadow-xl">
          <Boxes size={13} className={view.explode > 0 ? "text-accent-soft" : "text-slate-400"} />
          <span className="font-medium">Explode</span>
          <input type="range" min={0} max={1} step={0.05} value={view.explode} onChange={(e) => setView({ explode: Number(e.target.value) })}
                 className="w-28 accent-accent" aria-label="Exploded view" data-testid="explode-slider" />
        </div>
      )}

      {/* motion preview */}
      {build.kinematics && build.kinematics.length > 0 && (
        <div className="pointer-events-auto absolute bottom-8 left-1/2 flex max-w-[calc(100%-1rem)] -translate-x-1/2 items-center gap-2 whitespace-nowrap rounded-lg border border-white/[0.07] bg-raised px-2 py-1 text-[12px] text-slate-300 shadow-xl">
          <button onClick={() => setView({ motion: !view.motion })} aria-label={view.motion ? "Pause motion" : "Play motion"}
            className={clsx("flex items-center gap-1 rounded-md px-2 py-1 font-medium", view.motion ? "bg-accent/15 text-accent-soft" : "hover:bg-white/5")}>
            {view.motion ? <Pause size={13} /> : <Play size={13} />}{view.motion ? "Pause" : "Play motion"}
          </button>
          <input type="range" min={5} max={120} step={5} value={view.rpm} onChange={(e) => setView({ rpm: Number(e.target.value) })}
                 className="w-20 accent-accent" aria-label="Input speed (rpm)" />
          <span className="hidden truncate font-mono text-slate-400 sm:inline" data-testid="motion-rpm">
            {build.kinematics.map((k) => `${k.component} ${Number((view.rpm * Math.abs(k.ratio)).toFixed(1))} rpm${k.ratio < 0 ? " ↺" : ""}`).join(" · ")}
          </span>
        </div>
      )}

      {/* camera */}
      <div className="pointer-events-auto absolute right-2 top-2 z-30 flex max-w-[calc(100%-4rem)] flex-wrap items-center justify-end gap-0.5 rounded-lg sm:right-3 sm:top-3 sm:gap-1 border border-white/[0.07] bg-raised p-1 shadow-xl">
        {presets.map((p) => (
          <button key={p.id} onClick={() => requestView(p.id)}
            className="rounded-md px-1.5 py-1.5 text-[12px] font-medium text-slate-400 hover:bg-white/5 hover:text-slate-100 sm:px-2.5">{p.label}</button>
        ))}
        <div className="mx-1 h-5 w-px bg-white/10" />
        <button onClick={() => setView({ camera: view.camera === "perspective" ? "orthographic" : "perspective" })}
          className="rounded-md px-1.5 py-1.5 text-[12px] font-medium text-slate-300 hover:bg-white/5 sm:px-2.5" title="Toggle projection">
          {view.camera === "perspective" ? "Perspective" : "Orthographic"}
        </button>
        <button onClick={() => requestView("fit")} className="rounded-md px-1.5 py-1.5 text-[12px] font-medium text-slate-400 hover:bg-white/5 hover:text-slate-100 sm:px-2.5" title="Reset camera">Reset</button>
      </div>

      {/* below the camera buttons, one under the other; each in its own place where the view is wide enough for them side by side */}
      <div className="pointer-events-none absolute bottom-2 right-2 top-[5.5rem] flex flex-col items-end gap-1.5 sm:right-3 xl:contents">
      {/* section slider */}
      {view.section && (
        <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-white/[0.07] bg-raised px-2 py-1 shadow-xl sm:px-3 sm:py-2 xl:absolute xl:left-16 xl:top-16">
          <span className="text-[12px] text-slate-400">Section Z</span>
          <input type="range" min={0.02} max={0.98} step={0.01} value={view.sectionPos}
            onChange={(e) => setView({ sectionPos: Number(e.target.value) })} className="w-20 accent-accent sm:w-36" aria-label="Section position" />
          <span className="w-16 font-mono text-[12px] text-slate-300">
            {fmtLen(build.analysis.totals.bbox.min[2] + (build.analysis.totals.bbox.max[2] - build.analysis.totals.bbox.min[2]) * view.sectionPos, units, 1)}
          </span>
        </div>
      )}

      {/* components */}
      {build.components.length > 1 && (
        <div className="pointer-events-auto min-h-0 w-40 overflow-y-auto rounded-lg sm:w-44 xl:absolute xl:right-3 xl:top-14 border border-white/[0.07] bg-raised p-1.5 shadow-xl"
             data-testid="components-panel">
          <button onClick={() => setCompsOpen(!compsOpen)} aria-expanded={compsOpen} data-testid="components-toggle"
            className={clsx("flex w-full items-center gap-1.5 px-1.5 pt-0.5 text-[12px] font-semibold text-slate-300 hover:text-slate-300", compsOpen ? "pb-1" : "pb-0.5")}>
            <Boxes size={11} />Components<span className="font-mono text-slate-500">{build.components.length}</span>
            <ChevronDown size={12} className={clsx("ml-auto transition-transform", !compsOpen && "-rotate-90")} />
          </button>
          {compsOpen && build.components.map((c) => (
            <button key={c.name} onClick={() => toggleHidden(c.name)} aria-pressed={!hidden[c.name]}
              className="flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-[13px] text-slate-300 hover:bg-white/5">
              <span className="h-2.5 w-2.5 rounded-sm ring-1 ring-white/20" style={{ background: c.color }} />
              <span className={clsx("flex-1", hidden[c.name] && "text-slate-600 line-through")}>{c.name}</span>
              {hidden[c.name] ? <EyeOff size={12} className="text-slate-600" /> : <Eye size={12} className="text-slate-500" />}
            </button>
          ))}
        </div>
      )}
      </div>

      {/* hints & selection */}
      {/* a part that moves or comes apart has its controls at the bottom centre: the hints then stand above them */}
      <div className={clsx("pointer-events-none absolute left-3 flex flex-col gap-2", build.explode?.length ? "bottom-28" : build.kinematics?.length ? "bottom-[4.5rem]" : "bottom-3")} data-testid="view-hints">
        {/* picking without a pointer: drawn once the keyboard gets to it */}
        {(tool === "select" || tool === "measure") && (
          <div className="pointer-events-auto sr-only focus-within:not-sr-only">
            <FacePicker key={tool} className="w-72 max-w-full rounded-lg bg-raised p-1.5 shadow-xl ring-1 ring-white/10" components={build.components}
              action={tool === "measure" ? () => "Use its centre" : undefined}
              onPick={(c, f) => addMeasure(build.components.find((x) => x.name === c)!.mesh.faces[f].center as [number, number, number])} />
          </div>
        )}
        {tool === "measure" && (
          <div className="pointer-events-auto flex items-center gap-2 rounded-md bg-[#facc15]/10 px-2.5 py-1.5 text-[12px] text-[#fde68a] ring-1 ring-[#facc15]/30">
            {measure.length < 2 ? `Click two points on the model (${measure.length}/2)` : "Click again to start a new measurement"}
            {/* the figure itself is drawn on the model */}
            <span role="status" className="sr-only" data-testid="measure-result">
              {measure.length === 2 ? fmtLen(Math.hypot(...measure[0].p.map((v, i) => v - measure[1].p[i])), units, 3) : ""}
            </span>
            {measure.length > 0 && <button className="underline" onClick={clearMeasure}>clear</button>}
          </div>
        )}
        {featureFocus && (
          <div className="pointer-events-auto flex items-center gap-2 rounded-md bg-[#22d3ee]/10 px-2.5 py-1.5 text-[12px] text-cyan-100 ring-1 ring-[#22d3ee]/35">
            <span className="h-2 w-2 rounded-sm bg-[#22d3ee]" />
            Feature: <span className="font-semibold">{featureFocus}</span>
            <span className="font-mono text-cyan-300/70">
              {build.components.reduce((n, c) => n + c.mesh.faces.filter((f) => f.feature === featureFocus).length, 0)} faces
            </span>
            <button className="ml-1 underline" onClick={() => setFeatureFocus(null)}>clear</button>
          </div>
        )}
        {tool === "select" && !face && (
          <div className="rounded-md bg-white/5 px-2.5 py-1.5 text-[12px] text-slate-400 ring-1 ring-white/10">Click a face to inspect it</div>
        )}
        {face && (
          <div className="pointer-events-auto w-64 rounded-lg border border-[#3b82f6]/30 bg-raised p-3 text-[13px] shadow-xl">
            <div className="mb-1.5 flex items-center justify-between">
              <span className="font-semibold text-slate-100">Face #{face.id}</span>
              <span className="rounded bg-[#3b82f6]/15 px-1.5 py-0.5 font-mono text-[11px] text-[#93c5fd]">{face.type}</span>
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 font-mono text-[12px]">
              <dt className="text-slate-500">Area</dt><dd className="text-right text-slate-200">{fmtArea(face.area, units)}</dd>
              {face.radius != null && (<><dt className="text-slate-500">Diameter</dt><dd className="text-right text-slate-200">Ø {fmtLen(face.radius * 2, units, 3)}</dd></>)}
              {face.axis && (<><dt className="text-slate-500">Axis</dt><dd className="text-right text-slate-200">{face.axis.map((v) => v.toFixed(2)).join(", ")}</dd></>)}
              {face.normal && (<><dt className="text-slate-500">Normal</dt><dd className="text-right text-slate-200">{face.normal.map((v) => v.toFixed(2)).join(", ")}</dd></>)}
              <dt className="text-slate-500">Centre</dt><dd className="text-right text-slate-200">{face.center.map((v) => v.toFixed(2)).join(", ")}</dd>
            </dl>
            {face.feature && (
              <button onClick={() => { setFeatureFocus(face.feature!); setRightTab("features"); }}
                className="mt-2 w-full truncate rounded-md bg-[#22d3ee]/10 px-2 py-1 text-left text-[12px] text-cyan-200 ring-1 ring-[#22d3ee]/30 hover:bg-[#22d3ee]/20">
                Created by feature: <span className="font-semibold">{face.feature}</span>
              </button>
            )}
          </div>
        )}
      </div>

      <div className="pointer-events-none absolute bottom-3 right-28 hidden rounded bg-ground/80 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 lg:block">
        Built in {build.timing_ms.build + build.timing_ms.tessellate} ms
      </div>

      {busy && (
        <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 overflow-hidden bg-transparent">
          <div className="h-full w-1/3 animate-[forgebar_1.1s_ease-in-out_infinite] bg-gradient-to-r from-transparent via-accent to-transparent" />
        </div>
      )}
    </>
  );
}
