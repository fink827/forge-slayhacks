"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Box, Hammer, Loader2 } from "lucide-react";
import { ApiError } from "@/lib/api";
import { AR_BUTTON, device, forgetTable, quickLook, sceneViewer, tableFiles, type Device, type TableFiles, type Where } from "@/lib/ar";
import SiteNav from "../SiteNav";
import { Facts } from "./OnTable";
import QrCode from "./QrCode";

/** What a phone opens from the code on a computer's screen: the machine, one large button that stands it on the table, and
 *  the way to the steps that build it. Light on purpose: no 3D view is loaded here. */
export default function TablePage() {
  const [at, setAt] = useState<{ where: Where; query: string } | null>(null);
  const [on, setOn] = useState<Device | null>(null);
  const [files, setFiles] = useState<TableFiles | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback((w: Where) => {
    setError(null);
    tableFiles(w).then(setFiles, (e) => setError(e instanceof ApiError ? e.message : "FORGE could not be reached."));
  }, []);
  useEffect(() => {
    setOn(device());
    const q = new URLSearchParams(window.location.search), share = q.get("share"), example = q.get("example");
    const w = share ? { where: { share }, query: `share=${encodeURIComponent(share)}` } : { where: { example: example ?? "robot_chassis" }, query: `example=${encodeURIComponent(example ?? "robot_chassis")}` };
    setAt(w); load(w.where);
  }, [load]);

  const picture = files && /* eslint-disable-next-line @next/next/no-img-element -- drawn by the server from the same solids as the file */
    <img src={files.files.webp} width={900} height={900} alt={`${files.name}, as it will stand on your table`} data-testid="table-picture" className="mx-auto block max-h-[46dvh] w-full object-contain" />;
  const second = "flex h-12 items-center justify-center gap-2 rounded-lg px-4 text-[15px] font-semibold text-slate-100 ring-1 ring-white/15 hover:bg-white/[0.05]";
  return (
    <div className="flex min-h-dvh flex-col bg-ground text-slate-200" data-testid="table-page">
      <SiteNav />
      <main className="mx-auto flex w-full max-w-md flex-1 flex-col gap-4 px-5 pb-8 pt-4">
        <h1 className="text-[22px] font-semibold leading-tight text-slate-50">{files?.name ?? (error ? "This machine did not open" : "Your machine")}</h1>
        <div className="grid min-h-[14rem] flex-1 place-items-center">
          {files ? (on === "apple" ? <a rel="ar" href={quickLook(files)} className="block w-full">{picture}</a> : picture)
            : !error && <p role="status" className="flex items-center gap-2 text-[14px] text-slate-400"><Loader2 size={16} aria-hidden className="animate-spin text-accent" />Getting it ready for your table…</p>}
          {error && <div className="text-[15px] leading-relaxed"><p role="alert" data-testid="table-page-error">{error}</p>
            <button onClick={() => { forgetTable(); if (at) load(at.where); }} className="mt-3 h-11 rounded-lg px-4 text-[15px] font-semibold text-slate-100 ring-1 ring-white/15 hover:bg-white/[0.05]">Try again</button></div>}
        </div>
        {files && on === "apple" && <a rel="ar" href={quickLook(files)} data-testid="table-page-ar" className="block w-full rounded-[10px]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={AR_BUTTON} alt="See it on your table" width={320} height={56} className="block w-full" /></a>}
        {files && on === "android" && <a href={sceneViewer(files, window.location.href)} data-testid="table-page-scene" className="flex h-14 items-center justify-center gap-2 rounded-lg bg-accent text-[17px] font-semibold text-on-accent hover:bg-accent-hover"><Box size={20} aria-hidden />See it on your table</a>}
        {files && on === "computer" && <div className="flex items-center gap-4" data-testid="table-page-computer">
          <QrCode url={window.location.href} className="block h-32 w-32 shrink-0" />
          <p className="text-[14px] leading-relaxed">A computer cannot look at your table. Open this page with your phone&apos;s camera.</p></div>}
        <Facts files={files} className="leading-relaxed" />
        {at && <div className="grid gap-2">
          <Link href={`/systems?${at.query}&guide=1`} prefetch={false} data-testid="table-page-guide" className={second}><Hammer size={16} aria-hidden className="text-accent" />Build it, step by step</Link>
          <Link href={`/systems?${at.query}`} prefetch={false} data-testid="table-page-machine" className="grid h-11 place-items-center text-[14px] text-slate-300 underline-offset-4 hover:underline">Open the whole machine</Link>
        </div>}
      </main>
    </div>
  );
}
