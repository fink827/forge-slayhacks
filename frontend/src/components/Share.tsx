"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useState } from "react";
import clsx from "clsx";
import { Boxes, Copy, Download, Eye, Loader2, X } from "lucide-react";
import { api, baseHeaders } from "@/lib/api";
import { canOpenAr } from "@/lib/ar";
import { useForge } from "@/lib/store";
import type { SharedDesign } from "@/lib/types";
import ViewNote from "./ViewNote";
import ViewportHud from "./ViewportHud";
import { SharedRequirements } from "./Requirements";
import { AnalysisPanel, FeatureTree, ManufacturePanel } from "./Panels";
import { panelProps, tabKeys, tabProps } from "@/lib/tabs";

const Viewport = dynamic(() => import("./Viewport"), { ssr: false, loading: () => <ViewNote /> });

// AR Quick Look wants the link's only child to be an image: the button is drawn as one
const AR_BADGE = "data:image/svg+xml;utf8," + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="112" height="32" viewBox="0 0 112 32">' +
  '<rect width="112" height="32" rx="6" fill="#0369a1"/>' +
  '<text x="56" y="21" text-anchor="middle" font-family="-apple-system,Helvetica,Arial,sans-serif" font-size="13" font-weight="600" fill="#fff">View in AR</text></svg>');
const TABS = [{ id: "analysis", label: "Checks" }, { id: "features", label: "Steps" }, { id: "make", label: "Print" }, { id: "requirements", label: "Goals" }] as const;

/** A shared design: one version of someone's project, to look at, measure and download.
 *  Nothing here can change it; "Open a copy" starts an independent design in the visitor's
 *  own workspace. */
export default function ShareView({ token: pageToken }: { token: string }) {
  // "_" is the desktop app's one static share page, served for every /s/<token>: take the token
  // from the address instead
  const [token] = useState(() => pageToken !== "_" || typeof window === "undefined" ? pageToken
    : decodeURIComponent(window.location.pathname.split("/").filter(Boolean).pop() || "_"));
  const build = useForge((s) => s.build);
  const [shared, setShared] = useState<SharedDesign | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("analysis");
  const [busy, setBusy] = useState<string | null>(null);
  const [said, setSaid] = useState("");   // what the status line reads out
  const [ar, setAr] = useState(false);
  useEffect(() => setAr(canOpenAr()), []);
  useEffect(() => { void import("./Viewport").catch(() => undefined); }, []);   // the 3D code arrives while the part is built, not after
  // the shared version as USDZ at true size; `allowsContentScaling=0` keeps AR Quick Look at 1:1
  const usdzHref = shared ? `/api/share/${encodeURIComponent(token)}/${encodeURIComponent(
    (shared.name.replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "") || "forge"))}.usdz` : null;

  useEffect(() => {
    let live = true;
    useForge.setState({ project: null, build: null, rightTab: "analysis" });
    (async () => {
      try {
        const s = await api.shared(token);
        if (!live) return;
        setShared(s);
        const b = await api.build(s.spec);
        if (!live) return;
        useForge.setState({ build: b, hidden: {}, selection: null, measure: [] });
        useForge.getState().requestView("fit");
      } catch (e) {
        if (live) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => { live = false; };
  }, [token]);

  useEffect(() => { if (shared) document.title = `${shared.name} · FORGE`; }, [shared]);

  async function download(fmt: "step" | "stl") {
    if (!shared) return;
    setBusy(fmt);
    setError(null);
    setSaid(`Making the ${fmt.toUpperCase()} file…`);
    try {
      const res = await fetch(`/api/export/${fmt}`, { method: "POST", headers: { "Content-Type": "application/json", ...baseHeaders() },
                                                     body: JSON.stringify({ spec: shared.spec }) });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `The server could not make the file (${res.status}).`);
      const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || `forge.${fmt}`;
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url; a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      setSaid(`The ${fmt.toUpperCase()} file is downloading.`);
    } catch (e) {
      setSaid("");  // the error is an alert
      setError(e instanceof Error ? e.message : String(e));
    }
    setBusy(null);
  }

  async function openCopy() {
    if (!shared) return;
    setBusy("copy");
    setError(null);
    if (await useForge.getState().startFromSpec(shared.spec, `${shared.name} (copy)`)) window.location.href = "/parts";
    else {
      setError(useForge.getState().error?.message ?? "The copy could not be made.");
      setBusy(null);
    }
  }

  // the workspace must not start from the shared design as if it were the visitor's own
  const leave = () => useForge.setState({ build: null, project: null });

  if (error && !build) {
    return (
      <div className="grid h-screen w-screen place-items-center bg-ground px-6 text-slate-200" data-testid="share-missing">
        <div className="max-w-md text-center">
          <div className="text-[15px] font-semibold text-slate-100">This design isn&apos;t available</div>
          <p className="mt-2 text-[13px] leading-relaxed text-slate-400">{error}</p>
          <Link href="/" onClick={leave} className="mt-4 inline-block rounded-md bg-accent px-3 py-2 text-[13px] font-semibold text-on-accent hover:bg-accent-hover">Open FORGE</Link>
        </div>
      </div>
    );
  }

  const btn = "hit-44-box flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2 text-[13px] text-slate-300 ring-1 ring-inset ring-white/10 hover:bg-white/5 disabled:opacity-40 sm:px-2.5";
  return (
    <div className="flex h-dvh w-screen flex-col overflow-hidden bg-ground text-slate-200" data-testid="share-view">
      {/* on a phone the name has a row of its own under the buttons: beside them it had about 45 px ("Roun…") */}
      <header className="flex min-h-12 shrink-0 items-center gap-x-1.5 border-b border-white/[0.06] bg-panel px-3 max-sm:flex-wrap max-sm:pt-0.5 sm:h-12">
        <Link href="/" onClick={leave} className="shrink-0 text-[14px] font-bold tracking-[0.04em] text-slate-50">FORGE</Link>
        {/* the version goes with the name on the phone's own row: with the buttons it pushed them to a second row at 320 px,
            which took 44 px more from the panel (no row of its own at sm and up: `contents`) */}
        <div className="flex min-w-0 items-center gap-1.5 max-sm:order-last max-sm:w-full max-sm:pb-2 sm:contents">
          <span className="min-w-0 truncate text-[13px] font-medium text-slate-100 sm:ml-2" data-testid="share-name">{shared?.name ?? "Loading…"}</span>
          {shared && <span className="shrink-0 rounded bg-white/5 px-1.5 py-0.5 font-mono text-[11px] text-slate-400">v{shared.version}</span>}
        </div>
        <span className="hidden items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-slate-400 ring-1 ring-white/10 sm:flex">
          <Eye size={11} />Shared design · read-only
        </span>
        <div className="flex-1" />
        <button disabled={!build || !!busy} onClick={() => download("step")} className={btn} data-testid="share-step">
          {busy === "step" ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} className="hidden sm:block" />}STEP
        </button>
        <button disabled={!build || !!busy} onClick={() => download("stl")} className={btn} data-testid="share-stl">
          {busy === "stl" ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} className="hidden sm:block" />}STL
        </button>
        <button disabled={!build || !!busy} onClick={openCopy} data-testid="share-copy"
          className="hit-44-box flex shrink-0 items-center gap-1.5 whitespace-nowrap bg-accent px-2 text-[13px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500 sm:px-3">
          {busy === "copy" ? <Loader2 size={13} className="animate-spin" /> : <Copy size={13} />}<span>Open a copy<span className="hidden sm:inline"> in FORGE</span></span>
        </button>
        {/* always there, so that a download is read out when it starts (the buttons only show a spinner) */}
        <div aria-live="polite" className="sr-only" data-testid="share-status">{said}</div>
      </header>
      {error && (
        <div role="alert" data-testid="share-error" className="flex shrink-0 items-start gap-3 bg-[#2a1a17] px-3 py-2 text-[13px] leading-snug text-red-200">
          <span className="min-w-0 flex-1">{error} You can try again.</span>
          <button onClick={() => setError(null)} aria-label="Dismiss error" className="hit mt-0.5 text-red-300/60 hover:text-red-200"><X size={14} /></button>
        </div>
      )}
      {usdzHref && ar && (
        <div className="flex shrink-0 items-center gap-3 border-b border-white/[0.06] bg-sky-500/[0.06] px-3 py-2" data-testid="share-ar-bar">
          <span className="min-w-0 flex-1 text-[13px] leading-snug text-slate-300">See it on your desk at its real size.</span>
          <a rel="ar" href={`${usdzHref}#allowsContentScaling=0`} data-testid="share-ar" className="hit-44 block shrink-0">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={AR_BADGE} alt="View in AR" width={112} height={32} />
          </a>
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <main className="relative min-h-[38vh] min-w-0 flex-1">
          {build ? (
            <>
              <div className="absolute inset-0"><Viewport /></div>
              <div className="pointer-events-none absolute inset-0"><ViewportHud /></div>
            </>
          ) : (
            <div className="absolute inset-0 grid place-items-center">
              <div role="status" className="flex items-center gap-3 rounded-lg bg-raised px-4 py-3 text-[13px] text-slate-300 ring-1 ring-white/10">
                <Boxes size={16} className="animate-pulse text-accent" />Building the shared design…
              </div>
            </div>
          )}
        </main>
        {/* on a phone the name's own row makes the header 27 px taller: the panel gives that up, not the view */}
        <aside className="flex h-[52vh] min-h-0 w-full flex-col max-sm:h-[calc(52vh-27px)] md:shrink-0 border-t border-white/[0.06] bg-panel md:h-auto md:w-[340px] md:border-l md:border-t-0 xl:w-[392px]">
          <div role="tablist" aria-label="Design panels" onKeyDown={tabKeys} className="flex h-10 shrink-0 items-stretch border-b border-white/[0.06] px-1.5">
            {TABS.filter((t) => t.id !== "requirements" || shared?.has_requirements).map((t) => (
              <button key={t.id} {...tabProps(t.id, tab === t.id)} onClick={() => setTab(t.id)}
                className={clsx("relative flex flex-1 items-center justify-center px-1 text-[12px] font-medium transition-colors",
                  tab === t.id ? "text-slate-50" : "text-slate-500 hover:text-slate-200")}>
                {t.label}
                {tab === t.id && <i aria-hidden className="absolute inset-x-1 -bottom-px h-0.5 bg-accent" />}
              </button>
            ))}
          </div>
          <div {...panelProps(tab)} className="min-h-0 flex-1">
            {/* the panels say "No design yet." without one: here one is on its way */}
            {!build && tab !== "requirements" && <p className="p-4 text-[13px] text-slate-500">The measurements appear here once the part is built.</p>}
            {build && tab === "analysis" && <AnalysisPanel />}
            {build && tab === "features" && <FeatureTree />}
            {build && tab === "make" && <ManufacturePanel />}
            {tab === "requirements" && <SharedRequirements token={token} />}
          </div>
          {usdzHref && !ar && (
            <p className="border-t border-white/[0.06] px-3 py-2 text-[12px] leading-snug text-slate-400" data-testid="share-ar-hint">
              Open this link on an iPhone or iPad to place the part on your desk at true size in AR, or{" "}
              <a href={usdzHref} download className="text-sky-300 underline-offset-2 hover:underline" data-testid="share-usdz">download it as USDZ</a>.
            </p>
          )}
          <p className="border-t border-white/[0.06] px-3 py-2 text-[11px] leading-snug text-slate-500">
            The geometry is rebuilt from the shared specification by the same CAD kernel, so every number here is measured, not a picture.
          </p>
        </aside>
      </div>
    </div>
  );
}
