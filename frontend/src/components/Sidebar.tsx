"use client";
import { Bookmark, Clock, Cog, FolderOpen, GitCompare, History, LayoutTemplate, Plus, RotateCcw, Trash2 } from "lucide-react";
import clsx from "clsx";
import { useForge, type ListState, type SidebarSection } from "@/lib/store";
import { TemplateIcon } from "./TemplateIcon";
import ApiKeySettings from "./ApiKeySettings";
import { activeAi } from "@/lib/llm";
import Thumb from "./Thumb";

function ago(t: number) {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

const SOURCE_LABEL: Record<string, string> = { solver: "Solver", agent: "AI agent", llm: "AI", rules: "Parser", manual: "Edit", template: "Template", restore: "Restore", import: "Import", fix: "Review" };

/** In place of a list that is not there: still being read, not readable, or empty. */
function ListNote({ state, what, empty }: { state: ListState; what: string; empty: string | null }) {
  const { health, init, refreshLists, clearError } = useForge();
  if (state === "failed") {
    return (
      <p role="alert" className="px-2 py-3 text-[13px] text-red-300">
        Your {what} could not be loaded. <button className="underline hover:text-red-200" onClick={() => { clearError(); if (health) refreshLists(); else init(); }}>Try again</button>
      </p>
    );
  }
  const text = state === "loading" ? "Loading…" : empty;
  return text && <p className="px-2 py-3 text-[13px] text-slate-500">{text}</p>;
}

/** Shown on hover or keyboard focus on a desktop; only then can a click land on it. */
const ROW_ACTION = "hit text-slate-600 hover:text-red-400 lg:pointer-events-none lg:opacity-0 lg:group-has-[:focus-visible]:pointer-events-auto lg:group-has-[:focus-visible]:opacity-100 lg:group-hover:pointer-events-auto lg:group-hover:opacity-100";

export default function Sidebar() {
  const s = useForge();
  const nav: { id: SidebarSection; label: string; icon: typeof FolderOpen }[] = [
    { id: "projects", label: "Projects", icon: FolderOpen },
    { id: "history", label: "Design history", icon: History },
    { id: "components", label: "Saved parts", icon: Bookmark },
    { id: "templates", label: "Templates", icon: LayoutTemplate },
    { id: "settings", label: "Settings", icon: Cog },
  ];
  const versions = s.project ? [...s.project.versions].sort((a, b) => b.number - a.number) : [];
  // A project whose only request was refused has no design: it isn't listed unless it is the one open
  // (judge-pass log #11; the conversation is still kept)
  const projects = s.projects.filter((p) => p.versions > 0 || p.id === s.project?.id);

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-white/[0.06] bg-panel"
      onClick={(e) => { if ((e.target as HTMLElement).closest("[data-closes-drawer]")) s.setDrawer(false); }}>
      <div className="p-2">
        <button data-closes-drawer onClick={() => { s.stopTour(); s.newDesign(); }}
          className="flex w-full items-center justify-center gap-2 rounded-lg py-2 text-[14px] font-medium text-slate-100 ring-1 ring-white/[0.12] transition-colors hover:bg-white/[0.06]">
          <Plus size={14} />New design
        </button>
      </div>
      <nav className="px-2">
        {nav.map((n) => (
          <button key={n.id} onClick={() => s.setSidebar(n.id)} aria-current={s.sidebar === n.id ? "page" : undefined}
            className={clsx("flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[14px]",
              s.sidebar === n.id ? "bg-white/[0.07] text-slate-100" : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-200")}>
            <n.icon size={14} />{n.label}
            {n.id === "history" && s.project && <span className="ml-auto font-mono text-[11px] text-slate-500">{s.project.versions.length}</span>}
            {n.id === "projects" && (s.lists.projects === "ready" || projects.length > 0) && <span className="ml-auto font-mono text-[11px] text-slate-500">{projects.length}</span>}
          </button>
        ))}
      </nav>
      <div className="mx-3 my-2 h-px bg-white/[0.06]" />
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {s.sidebar === "projects" && (
          <div className="space-y-0.5">
            <ListNote state={s.lists.projects} what="projects" empty={projects.length ? null : "No projects yet — describe a part to start one."} />
            {projects.map((p) => (
              <div key={p.id} className={clsx("group flex items-center gap-2 rounded-md px-2 py-1.5",
                s.project?.id === p.id ? "bg-white/[0.07]" : "hover:bg-white/[0.04]")}>
                <button data-closes-drawer className="flex min-w-0 flex-1 items-center gap-2.5 text-left" onClick={() => { s.stopTour(); s.openProject(p.id); }}>
                  <Thumb cacheKey={p.head_version_id && `p:${p.id}:${p.head_version_id}`} projectId={p.id} versionId={p.head_version_id} template={p.template || ""} />
                  <div className="min-w-0">
                    <div className="truncate text-[13px] text-slate-200">{p.name}</div>
                    <div className="text-[11px] text-slate-500">
                      {p.summary ? `${p.summary.mass_g.toFixed(1)} g · ` : ""}{p.versions} ver · {ago(p.updated_at)}
                    </div>
                  </div>
                </button>
                <button title="Delete project" aria-label={`Delete ${p.name}`} onClick={() => confirm(`Delete “${p.name}”? This removes all its versions.`) && s.deleteProject(p.id)}
                  className={ROW_ACTION}><Trash2 size={13} /></button>
              </div>
            ))}
          </div>
        )}

        {s.sidebar === "history" && (
          <div className="relative space-y-0.5">
            {!s.project && <p className="px-2 py-3 text-[13px] text-slate-500">Open a project to see its version history.</p>}
            {versions.map((v) => {
              const isHead = v.id === s.project?.head_version_id;
              return (
                <div key={v.id} className={clsx("group rounded-md px-2 py-1.5", isHead ? "bg-white/[0.07]" : "hover:bg-white/[0.04]")}>
                  <button onClick={() => s.setHead(v.id)} className="w-full text-left">
                    <div className="flex items-center gap-2">
                      <span className={clsx("h-1.5 w-1.5 rounded-full", isHead ? "bg-accent" : "bg-slate-600")} />
                      <span className="font-mono text-[12px] text-slate-400">v{v.number}</span>
                      <span className="rounded bg-white/5 px-1 text-[11px] text-slate-500">{SOURCE_LABEL[v.source] || v.source}</span>
                      <span className="ml-auto text-[11px] text-slate-500">{ago(v.created_at)}</span>
                    </div>
                    <div className="mt-0.5 line-clamp-2 pl-3.5 text-[12px] text-slate-300">{v.message}</div>
                    {v.summary && <div className="pl-3.5 font-mono text-[11px] text-slate-500">{(v.summary.volume_mm3 / 1000).toFixed(2)} cm³ · {v.summary.mass_g.toFixed(1)} g</div>}
                  </button>
                  {!isHead && (
                    <div className="mt-1 flex gap-3 pl-3.5 lg:opacity-60 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100">
                      <button onClick={() => s.startCompare(v.id)} className="flex items-center gap-1 text-[11px] text-slate-300 hover:underline">
                        <GitCompare size={10} />Compare with current
                      </button>
                      <button onClick={() => s.restore(v.id)} className="flex items-center gap-1 text-[11px] text-slate-300 hover:underline">
                        <RotateCcw size={10} />Restore
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {s.sidebar === "components" && (
          <div className="space-y-0.5">
            <ListNote state={s.lists.components} what="saved parts" empty={s.components.length ? null : "Save a design with “Save part” to reuse it here."} />
            {s.components.map((c) => (
              <div key={c.id} className="group flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-white/[0.04]">
                <button data-closes-drawer className="flex min-w-0 flex-1 items-center gap-2.5 text-left" onClick={() => { s.stopTour(); s.startFromSpec(c.spec, c.name); }}>
                  <Thumb cacheKey={`c:${c.id}`} spec={c.spec} template={c.spec.template} />
                  <div className="min-w-0">
                    <div className="truncate text-[13px] text-slate-200">{c.name}</div>
                    <div className="text-[11px] text-slate-500">{c.summary ? `${c.summary.material} · ${c.summary.mass_g.toFixed(1)} g` : c.spec.template}</div>
                  </div>
                </button>
                <button title="Remove" aria-label={`Remove ${c.name}`} onClick={() => confirm(`Remove “${c.name}” from Saved parts? Your projects stay as they are.`) && s.deleteComponent(c.id)} className={ROW_ACTION}><Trash2 size={13} /></button>
              </div>
            ))}
          </div>
        )}

        {s.sidebar === "templates" && (
          <div className="space-y-1">
            {s.templates.map((t) => (
              <button data-closes-drawer key={t.id} onClick={() => s.startFromTemplate(t.id)} disabled={!!s.busy}
                className="flex w-full items-start gap-2.5 rounded-md px-2 py-2 text-left hover:bg-white/[0.04] disabled:opacity-50">
                <TemplateIcon id={t.id} size={16} className="mt-0.5 shrink-0 text-slate-400" />
                <div className="min-w-0">
                  <div className="text-[13px] text-slate-200">{t.name}</div>
                  <div className="line-clamp-2 text-[12px] text-slate-500">{t.description}</div>
                </div>
              </button>
            ))}
          </div>
        )}

        {s.sidebar === "settings" && (
          <div className="space-y-3 px-1.5 text-[13px]">
            <div>
              <div className="mb-1 text-[12px] font-semibold text-slate-300">AI interpreter</div>
              <ApiKeySettings />
            </div>
            <div>
              <div className="mb-1 text-[12px] font-semibold text-slate-300">CAD kernel</div>
              <p className="text-slate-300">{s.health?.kernel} · CadQuery {s.health?.cadquery}</p>
              <p className="text-slate-500">Status: {s.health?.cad}</p>
            </div>
            <div>
              <div className="mb-1 text-[12px] font-semibold text-slate-300">Display units</div>
              <div className="flex gap-1">
                {(["mm", "in"] as const).map((u) => (
                  <button key={u} onClick={() => s.setUnits(u)} aria-pressed={s.units === u} className={clsx("rounded px-2.5 py-1", s.units === u ? "bg-white/10 text-slate-100" : "text-slate-500 hover:bg-white/5")}>{u}</button>
                ))}
              </div>
              <p className="mt-1 text-[12px] text-slate-500">Designs are stored in millimetres; inches are a display conversion.</p>
            </div>
            <div>
              <div className="mb-1 text-[12px] font-semibold text-slate-300">Shortcuts</div>
              <ul className="space-y-0.5 text-slate-400">
                <li><kbd className="font-mono text-slate-300">⌘Z / ⌘⇧Z</kbd> undo / redo version</li>
                <li><kbd className="font-mono text-slate-300">O S M</kbd> orbit / select / measure</li>
                <li><kbd className="font-mono text-slate-300">F</kbd> fit view · <kbd className="font-mono text-slate-300">1–4</kbd> iso/front/top/right</li>
              </ul>
            </div>
          </div>
        )}
      </div>
      <div className="flex items-center gap-2 border-t border-white/[0.06] px-3 py-2 text-[11px] text-slate-500">
        <span className={clsx("h-1.5 w-1.5 rounded-full", s.health?.cad === "ok" && (s.health.db ?? "ok") === "ok" ? "bg-emerald-500" : "bg-red-500")} />
        {s.health && (s.health.db ?? "ok") !== "ok" ? "This server cannot save designs right now" : s.health ? `Ready · ${(() => { const ai = activeAi(s.health, s.userKey, s.keyProvider); return ai ? `${ai.name} (${ai.yours ? "your key" : "server"})` : "read by fixed rules"; })()}` : "Connecting…"}
        <Clock size={11} className="ml-auto opacity-0" />
      </div>
    </aside>
  );
}
