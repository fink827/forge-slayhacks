"use client";
import { Bookmark, Check, ChevronDown, Copy, Download, Link2, Menu, FileBox, FileJson, FileText, Loader2, Redo2, Ruler, Table, Undo2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { api } from "@/lib/api";
import { useForge } from "@/lib/store";

import { saveExport, type Verification } from "@/lib/download";

/** `blank`: there is no design yet, so only the menu is here (none at a desktop once the sidebar is: `menuless`). */
export default function Toolbar({ blank, menuless, onMenu }: { blank?: boolean; menuless?: boolean; onMenu?: () => void }) {
  const { project, build, rename, undo, redo, units, setUnits, saveComponent, busy, setDrawer } = useForge();
  const [name, setName] = useState(project?.name || "");
  const [open, setOpen] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const [verified, setVerified] = useState<Verification | null>(null);
  const [exportErr, setExportErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [share, setShare] = useState<{ open: boolean; url: string | null; version: number | null; copied: boolean; error: string | null }>(
    { open: false, url: null, version: null, copied: false, error: null });
  const shareBox = useRef<HTMLDivElement>(null);
  const shareBtn = useRef<HTMLButtonElement>(null);
  const shareFirst = useRef<HTMLElement | null>(null);
  const menu = useRef<HTMLDivElement>(null);
  const menuBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => setShare({ open: false, url: null, version: null, copied: false, error: null }), [project?.id]);
  useEffect(() => { setVerified(null); setExportErr(null); }, [project?.id]);
  useEffect(() => setName(project?.name || ""), [project?.name]);
  // the popover takes the focus when it opens: the link, or the reason there is none
  useEffect(() => { if (share.open) shareFirst.current?.focus(); }, [share.open, share.url, share.error]);
  const [copyMsg, setCopyMsg] = useState("Link copied");
  const closeShare = () => { setShare((s) => ({ ...s, open: false })); shareBtn.current?.focus(); };
  // Escape closes the popover wherever the focus has gone since it opened (it is not a modal dialog)
  useEffect(() => {
    if (!share.open) return;
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") closeShare(); };
    document.addEventListener("keydown", h);
    return () => document.removeEventListener("keydown", h);
  }, [share.open]);
  // the same for the export menu
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); menuBtn.current?.focus(); } };
    document.addEventListener("keydown", h);
    return () => document.removeEventListener("keydown", h);
  }, [open]);
  useEffect(() => {
    const h = (e: MouseEvent) => {
      if (menu.current && !menu.current.contains(e.target as Node)) setOpen(false);
      if (shareBox.current && !shareBox.current.contains(e.target as Node)) setShare((s) => ({ ...s, open: false }));
    };
    window.addEventListener("mousedown", h);
    return () => window.removeEventListener("mousedown", h);
  }, []);

  const vs = project ? [...project.versions].sort((a, b) => a.number - b.number) : [];
  const hi = vs.findIndex((v) => v.id === project?.head_version_id);
  const head = hi >= 0 ? vs[hi] : null;

  async function doShare() {
    if (!project) return;
    const pid = project.id, here = () => useForge.getState().project?.id === pid;
    try {
      const s = await api.shareProject(pid);
      if (!here()) return;  // the link is for a design that is no longer open
      const url = `${window.location.origin}/s/${s.token}`;
      let copied = false;
      try { await navigator.clipboard.writeText(url); copied = true; } catch { /* no clipboard permission: the link is shown to copy by hand */ }
      if (here()) setShare({ open: true, url, version: s.version, copied, error: null });
    } catch (e) {
      if (here()) setShare({ open: true, url: null, version: null, copied: false, error: e instanceof Error ? e.message : String(e) });
    }
  }
  async function stopSharing() {
    if (!project) return;
    const pid = project.id;
    let error: string | null = null;
    try { await api.stopSharing(pid); } catch (e) { error = `Sharing may not have stopped, so the link may still work: ${e instanceof Error ? e.message : String(e)}`; }
    if (useForge.getState().project?.id !== pid) return;
    setShare((s) => (error ? { ...s, open: true, error } : { open: false, url: null, version: null, copied: false, error: null }));
    if (!error) shareBtn.current?.focus();   // the button that was pressed is gone
  }
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(share.url ?? "");
      setShare((s) => ({ ...s, copied: true }));
      setCopyMsg("");   // emptied and set again, so that every copy is read out, not only the first
      setTimeout(() => setCopyMsg("Link copied"), 120);
    } catch { /* ignore */ }
  }

  async function doExport(fmt: string, component?: string) {
    if (!project || !head) return;
    setExporting(fmt + (component || "")); setExportErr(null); setVerified(null);
    try {
      const v = await saveExport(project.id, head.id, fmt, component);
      if (v) setVerified(v);
    } catch (e) {
      setExportErr(e instanceof Error ? e.message : String(e));
    }
    setExporting(null);
  }

  const items = [
    { fmt: "step", label: "STEP (AP214)", sub: `CAD interchange · ${(build?.components.length ?? 1) > 1 ? "assembly" : "solid"}`, icon: FileBox },
    { fmt: "stl", label: "STL", sub: "3D printing · binary mesh", icon: FileBox },
    { fmt: "3mf", label: "3MF", sub: "Modern slicers", icon: FileBox },
    { fmt: "usdz", label: "USDZ (AR)", sub: "True size · AR Quick Look on iPhone/iPad", icon: FileBox },
    ...(build?.flat_pattern ? [{ fmt: "dxf", label: "DXF flat pattern", sub: "Laser / waterjet cutting · bend line", icon: FileBox }] : []),
    { fmt: "pdf", label: "PDF summary", sub: "Drawings, checks, BOM", icon: FileText },
    { fmt: "bom", label: "Bill of materials", sub: "CSV", icon: Table },
    { fmt: "json", label: "Design spec", sub: "Editable FORGE JSON", icon: FileJson },
  ];

  if (blank) {
    return (
      <header className={clsx("flex h-11 shrink-0 items-center gap-2 px-2 sm:px-3", menuless && "lg:hidden")}>
        <button aria-label="Open menu" onClick={onMenu} className="hit-44v flex h-8 items-center gap-2 rounded-md px-2 text-[13px] text-slate-400 hover:bg-white/5 hover:text-slate-100">
          <Menu size={16} />Menu
        </button>
        <div role="status" className="flex items-center gap-2 text-[12px] text-slate-400">{busy && <><Loader2 size={13} className="animate-spin text-accent" /><span className="sr-only md:not-sr-only">{busy.label}</span></>}</div>
      </header>
    );
  }

  return (
    // on a phone an open design's name has a row of its own under the buttons: beside them it had 96 px ("Rou…")
    <header className="flex min-h-12 shrink-0 items-center gap-x-1 border-b border-white/[0.06] bg-panel px-2 max-sm:flex-wrap sm:h-12 sm:gap-3 sm:px-3">
      {project && <h1 className="sr-only">FORGE: {project.name}</h1>}
      <button aria-label="Open menu" onClick={() => setDrawer(true)}
        className="hit-44v grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-300 hover:bg-white/5 lg:hidden"><Menu size={16} /></button>
      <div className={clsx("flex min-w-0 items-center gap-2", project && "max-sm:order-last max-sm:w-full max-sm:pb-2")}>
        {project ? (
          <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Design name" maxLength={120}
            onBlur={() => (name.trim() ? name !== project.name && rename(name) : setName(project.name))}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            className="min-w-0 truncate rounded-md bg-transparent px-2 py-1 text-[13px] font-medium max-sm:flex-1 sm:w-36 md:w-64 text-slate-100 outline-none hover:bg-white/5 focus:bg-white/5 focus:ring-2 focus:ring-accent-soft" />
        ) : <span className="whitespace-nowrap px-2 text-[13px] text-slate-500">New design</span>}
        {head && <span className="shrink-0 rounded bg-white/5 px-1.5 py-0.5 font-mono text-[11px] text-slate-400">v{head.number}</span>}
        {project && <span className="hidden text-[12px] text-slate-500 xl:inline">Autosaved</span>}
      </div>

      {/* with no design there is nothing to undo, and on a phone the two pushed Export to a second line */}
      <div className={clsx("flex shrink-0 items-center gap-0.5 sm:ml-2", !project && "max-sm:hidden")}>
        <button title="Undo (⌘Z)" aria-label="Undo (⌘Z)" disabled={hi <= 0 || !!busy} onClick={undo}
          className="hit-44v grid h-8 w-7 place-items-center rounded-md text-slate-400 hover:bg-white/5 hover:text-slate-100 disabled:opacity-30 sm:w-8"><Undo2 size={15} /></button>
        <button title="Redo (⌘⇧Z)" aria-label="Redo (⌘⇧Z)" disabled={hi < 0 || hi >= vs.length - 1 || !!busy} onClick={redo}
          className="hit-44v grid h-8 w-7 place-items-center rounded-md text-slate-400 hover:bg-white/5 hover:text-slate-100 disabled:opacity-30 sm:w-8"><Redo2 size={15} /></button>
      </div>

      <div className="flex-1 max-sm:h-12" />

      {/* always there, so that a screen reader hears each change; below md only the spinner is drawn. Beside the sidebar at
          1024 px a long label takes two lines, and the design's name gives way to it */}
      <div role="status" className="flex items-center gap-2 text-[12px] text-slate-400">{busy && <><Loader2 size={13} className="shrink-0 animate-spin text-accent" />
        <span title={busy.label} className="sr-only md:not-sr-only lg:min-w-[6.75rem]"><span className="leading-tight md:line-clamp-2">{busy.label}</span></span></>}</div>

      <div className="hidden items-center rounded-md bg-white/[0.04] p-0.5 ring-1 ring-white/[0.06] sm:flex" title="Display units (specs are stored in mm)">
        <Ruler size={12} className="mx-1.5 text-slate-500" />
        {(["mm", "in"] as const).map((u) => (
          <button key={u} onClick={() => setUnits(u)} aria-pressed={units === u}
            className={clsx("rounded px-2 py-1 text-[12px] font-medium", units === u ? "bg-white/10 text-slate-100" : "text-slate-500 hover:text-slate-300")}>{u}</button>
        ))}
      </div>

      <button disabled={!build} aria-label={saved ? "Saved" : "Save part"} onClick={async () => { if (await saveComponent()) { setSaved(true); setTimeout(() => setSaved(false), 1800); } }}
        className="hit-44v flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 text-[13px] text-slate-300 ring-1 ring-white/10 hover:bg-white/5 disabled:opacity-40">
        <Bookmark size={13} className={saved ? "fill-accent text-accent" : ""} /><span className="hidden md:inline">{saved ? "Saved" : "Save part"}</span>
      </button>

      <div className="relative" ref={shareBox}>
        <button ref={shareBtn} disabled={!head || !!busy} onClick={doShare} data-testid="share-button" aria-label="Share design" aria-haspopup="dialog" aria-expanded={share.open}
          title="Make a read-only link to this version"
          className="hit-44v flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[13px] text-slate-300 ring-1 ring-white/10 hover:bg-white/5 disabled:opacity-40">
          <Link2 size={13} /><span className="hidden md:inline">Share</span>
        </button>
        {share.open && (
          <div role="dialog" aria-label="Share link" className="fixed inset-x-2 top-14 z-50 rounded-lg border border-white/10 bg-raised p-3 text-[13px] shadow-2xl sm:absolute sm:inset-x-auto sm:right-0 sm:top-10 sm:w-[22rem]" data-testid="share-popover">
            <div className="absolute right-2 top-2"><button onClick={closeShare} aria-label="Close" className="hit block text-slate-500 hover:text-slate-200"><X size={14} /></button></div>
            {share.error && <div role="alert" tabIndex={-1} ref={(e) => { if (!share.url) shareFirst.current = e; }} className={clsx("pr-6 text-red-300 outline-none", share.url && "mb-2")}>{share.error}</div>}
            {share.url && (
              <>
                <div className="pr-6 font-medium text-slate-100">Read-only link to version {share.version}</div>
                <div className="mt-1.5 flex items-center gap-1.5">
                  <input readOnly value={share.url ?? ""} aria-label="Share link" data-testid="share-link" onFocus={(e) => e.target.select()} ref={(e) => { shareFirst.current = e; }}
                    className="min-w-0 flex-1 rounded-md bg-white/[0.04] px-2 py-1.5 font-mono text-[12px] text-slate-200 ring-1 ring-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft" />
                  <button title="Copy the link" aria-label="Copy link" onClick={copyLink}
                    className="hit-44 grid h-7 w-7 shrink-0 place-items-center rounded-md text-slate-300 ring-1 ring-white/10 hover:bg-white/5">
                    {share.copied ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
                  </button>
                </div>
                <p className="mt-1.5 text-[12px] leading-snug text-slate-500">
                  Anyone with the link can view this version and its requirements, measure it and download it. They can&apos;t change it, and they see nothing
                  else of your workspace. Later edits don&apos;t show through the link: share again for a newer version.
                </p>
                <button onClick={stopSharing} data-testid="share-stop" className="mt-2 text-[12px] text-red-300/90 hover:text-red-200">Stop sharing this design</button>
              </>
            )}
          </div>
        )}
        {/* always there, so that the copy is read out (the button's icon is all that changes); a live region,
            not a second status of the header, whose status is the page's own work */}
        <div aria-live="polite" className="sr-only" data-testid="share-copied">{share.open && share.copied ? copyMsg : ""}</div>
      </div>

      <div className="relative" ref={menu}>
        <button ref={menuBtn} disabled={!head} onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="true"
          className="hit-44v flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[13px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500">
          {exporting ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}Export<ChevronDown size={13} />
        </button>
        {open && (
          <div className="absolute right-0 top-10 z-50 w-[min(18rem,calc(100vw-1rem))] rounded-lg border border-white/10 bg-raised p-1.5 shadow-2xl">
            {items.map((it) => (
              <button key={it.fmt} onClick={() => doExport(it.fmt)} disabled={!!exporting}
                className="flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left hover:bg-white/5 disabled:opacity-50">
                <it.icon size={15} className="text-slate-400" />
                <div className="flex-1"><div className="text-[13px] font-medium text-slate-100">{it.label}</div><div className="text-[12px] text-slate-500">{it.sub}</div></div>
                {exporting === it.fmt && <Loader2 size={13} className="animate-spin text-slate-400" />}
              </button>
            ))}
            {build && build.components.length > 1 && (
              <div className="mt-1 border-t border-white/5 px-2.5 pt-2 text-[12px] text-slate-500">
                Per-component STL:
                <div className="mt-1 flex flex-wrap gap-1">
                  {build.components.map((c) => (
                    <button key={c.name} onClick={() => doExport("stl", c.name)} className="rounded bg-white/5 px-2 py-1 text-slate-300 hover:bg-white/10">{c.name}</button>
                  ))}
                </div>
              </div>
            )}
            {(verified || exportErr) && (
              <div role={exportErr ? "alert" : "status"} className={clsx("mt-1.5 rounded-lg px-2.5 py-2 text-[12px]", exportErr ? "bg-red-500/10 text-red-300" : verified?.ok ? "bg-emerald-500/10 text-emerald-300" : "bg-amber-500/10 text-amber-300")}>
                {exportErr ? exportErr : verified && (
                  <>
                    <div className="flex items-center gap-1 font-semibold">{verified.ok && <Check size={12} className="shrink-0" />}{verified.ok ? "Verified" : "Verification failed"} — {verified.format.toUpperCase()} · {(verified.bytes / 1024).toFixed(0)} KB</div>
                    <div className="mt-0.5 font-mono text-[11px] opacity-80">
                      {verified.format === "step" && `re-imported ${verified.reimported_solids} solid(s), volume Δ ${verified.volume_error_pct?.toExponential(1)} %`}
                      {verified.format === "stl" && `${verified.triangles?.toLocaleString()} tris, ${verified.watertight ? "watertight" : "OPEN"}, volume Δ ${verified.volume_error_pct?.toFixed(3)} %`}
                      {verified.format === "3mf" && `${verified.triangles?.toLocaleString()} tris`}
                      {verified.format === "usdz" && `read back: ${verified.triangles?.toLocaleString()} tris, ${verified.components} mesh(es), metres, volume Δ ${verified.volume_error_pct?.toFixed(3)} %`}
                      {verified.format === "dxf" && verified.checks && `read back: ${verified.checks.flat_length_mm.toFixed(2)} × ${verified.checks.flat_width_mm.toFixed(2)} mm, ${verified.checks.holes} holes, ${verified.checks.bend_lines} bend line`}
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </header>
  );
}
