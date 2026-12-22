"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import clsx from "clsx";
import { Check, Copy, Loader2, Smartphone, X } from "lucide-react";
import { device, quickLook, sceneViewer, sizeOf, tableFiles, tableLink, type Device, type TableFiles, type Where } from "@/lib/ar";
import { ApiError } from "@/lib/api";
import { systems, type SysSaved, type SysSpec } from "@/lib/systems";
import QrCode from "./QrCode";

const why = (e: unknown) => (e instanceof ApiError ? [e.message, ...(e.errors ?? [])].join(" ") : "FORGE could not be reached.");
/** Served on this computer only: a phone has no way to it. */
const onlyHere = (host: string) => /^(localhost|127\.|\[?::1)/.test(host) || host.endsWith(".localhost");

interface Machine {
  spec: SysSpec;
  /** The address that opens the machine as it is on screen, when it has one: `share=…` or `example=…`. */
  at?: string;
  /** Kept under the visitor's saved machines, as it is on screen. */
  saved?: SysSaved | null; onShared?: () => void;
}
const where = (m: Machine): Where => {
  const q = new URLSearchParams(m.at), example = q.get("example"), share = q.get("share");
  return example ? { example } : share ? { share } : { spec: m.spec };
};

/** "See it on your table": opens AR on an iPhone, iPad or Android phone; on a computer, the way to a phone. */
export function TableButton({ machine, disabled, narrow = false, className }: { machine: Machine; disabled?: boolean; /** On a phone: a third of the row of verbs. */ narrow?: boolean; className?: string }) {
  const [on, setOn] = useState<Device>("computer");
  useEffect(() => setOn(device()), []);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [files, setFiles] = useState<{ spec: SysSpec; f: TableFiles } | null>(null);
  const link = useRef<HTMLAnchorElement>(null);
  const go = useRef(false);      // the files were asked for with a press: AR opens as soon as they are there
  const now = useRef(machine.spec);
  now.current = machine.spec;
  const ready = files?.spec === machine.spec ? files.f : null;
  useEffect(() => { setError(null); go.current = false; setBusy(false); }, [machine.spec]);
  useEffect(() => { if (ready && go.current) { go.current = false; link.current?.click(); } }, [ready]);

  async function press() {
    if (on === "computer") { setOpen(true); return; }
    const spec = machine.spec;
    setBusy(true); setError(null); go.current = true;
    try { const f = await tableFiles(where(machine)); if (now.current === spec) setFiles({ spec, f }); }
    catch (e) { if (now.current === spec) { go.current = false; setError(why(e)); } }
    if (now.current === spec) setBusy(false);
  }
  const look = clsx("flex items-center whitespace-nowrap rounded-lg font-semibold text-slate-50 ring-1 disabled:opacity-50",
    narrow ? "h-11 w-full justify-center gap-1.5 bg-raised px-1 text-[13px] ring-accent/60 hover:bg-accent/15" : "h-10 gap-2 bg-raised/90 px-3.5 text-[13px] shadow-lg ring-white/15 hover:bg-raised hover:ring-accent/60");
  const face = <>{busy ? <Loader2 size={16} aria-hidden className="animate-spin text-accent" /> : <Smartphone size={16} aria-hidden className="text-accent" />}{narrow ? (busy ? "Getting ready…" : "On your table") : busy ? "Getting it ready…" : "See it on your table"}</>;
  return (
    <div className={className} data-testid="table-place">
      {/* AR Quick Look reads the link, whose only child has to be a picture: it is pressed by the button above it */}
      {ready && (on === "apple"
        ? <a ref={link} rel="ar" href={quickLook(ready)} tabIndex={-1} aria-hidden data-testid="table-ar" className="sr-only">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={ready.files.webp} alt="" width={1} height={1} /></a>
        : on === "android" && <a ref={link} href={sceneViewer(ready, window.location.href)} tabIndex={-1} aria-hidden data-testid="table-scene" className="sr-only">AR</a>)}
      <button onClick={() => { if (ready) link.current?.click(); else void press(); }} disabled={disabled || busy} data-testid="table-open"
        title="The whole machine at its real size, through your phone" className={look}>{face}</button>
      {error && <p role="alert" className={clsx("rounded-lg bg-[#2a1a17] px-3 py-2 text-[13px] leading-snug text-red-200", narrow ? "absolute bottom-full right-0 z-10 mb-2 w-72" : "mb-2 max-w-[19rem]")} data-testid="table-error">{error}</p>}
      {open && <PhoneDialog machine={machine} onClose={() => setOpen(false)} />}
    </div>
  );
}

/** The same for the steps to build it: the box that hands the machine to a phone. Nothing on a phone, which has it already. */
export function PhoneButton({ machine }: { machine: Machine }) {
  const [on, setOn] = useState<Device | null>(null);
  useEffect(() => setOn(device()), []);
  const [open, setOpen] = useState(false);
  if (on !== "computer") return null;
  return <>
    <button onClick={() => setOpen(true)} data-testid="guide-phone" className="hit-44v flex shrink-0 items-center gap-2 whitespace-nowrap rounded-md px-2.5 py-1.5 text-[13px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05]">
      <Smartphone size={15} aria-hidden className="text-accent" /><span className="max-sm:sr-only">Open on your phone</span></button>
    {open && <PhoneDialog machine={machine} steps onClose={() => setOpen(false)} />}
  </>;
}

/** On a computer: the code that opens this machine on a phone. A machine that is nowhere but on this page needs a link first,
 *  and what a link means is said before one is made. */
function PhoneDialog({ machine, steps = false, onClose }: { machine: Machine; steps?: boolean; onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => { const d = box.current; d?.showModal(); return () => d?.close(); }, []);
  const [at, setAt] = useState<string | null>(machine.at ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [files, setFiles] = useState<TableFiles | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  // made while the box is read, so that the phone does not wait for it
  const first = useRef(machine);
  useEffect(() => { tableFiles(where(first.current)).then((f) => { if (alive.current) setFiles(f); }, (e) => { if (alive.current) setError(why(e)); }); }, []);
  const here = onlyHere(window.location.hostname);
  const url = at && `${window.location.origin}/table?${at}`;

  async function make() {
    setBusy(true); setError(null);
    try {
      const { token } = machine.saved ? await systems.share(machine.saved.id) : await tableLink(machine.spec);
      if (machine.saved) machine.onShared?.();
      if (alive.current) setAt(`share=${token}`);
    } catch (e) { if (alive.current) setError(why(e)); }
    if (alive.current) setBusy(false);
  }
  return (
    // its keys are its own: the steps behind it listen for Escape and the arrows
    <dialog ref={box} onKeyDown={(e) => e.stopPropagation()} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => { if (e.target === box.current) onClose(); }} aria-labelledby="phone-title" data-testid="phone-dialog"
      className="m-auto w-[min(42rem,calc(100vw-1.5rem))] rounded-2xl bg-panel p-0 text-slate-200 shadow-2xl ring-1 ring-white/10 backdrop:bg-black/60">
      <div className="relative grid gap-6 p-6 sm:grid-cols-[15rem_minmax(0,1fr)] sm:p-7">
        <button onClick={onClose} aria-label="Close" data-testid="phone-close" className="absolute right-2 top-2 grid h-11 w-11 place-items-center text-slate-400 hover:text-slate-50"><X size={18} /></button>
        <div className="mx-auto grid h-60 w-60 place-items-center">
          {url && !here ? <QrCode url={url} className="block h-60 w-60" />
            : files ? /* eslint-disable-next-line @next/next/no-img-element -- drawn by the server from the same solids */
              <img src={files.files.webp} alt="" width={240} height={240} className="h-60 w-60 object-contain" />
            : <Loader2 size={22} aria-hidden className="animate-spin text-accent" />}
        </div>
        <div className="flex min-w-0 flex-col gap-3 text-[14px] leading-relaxed sm:pr-6">
          <h2 id="phone-title" className="text-[20px] font-semibold leading-tight text-slate-50">{steps ? "Open on your phone" : "See it on your table"}</h2>
          {here ? <p data-testid="phone-here">This FORGE runs on your computer only, so a phone cannot open it. On the FORGE website this shows a code for your phone.</p>
            : url ? <>
              <p>Point your phone&apos;s camera at the code. {steps ? "You get the steps to build it, and the machine on your table at its real size." : "The machine stands on your table at its real size. The steps to build it are there too."}</p>
              <Facts files={files} />
              <button onClick={() => { navigator.clipboard.writeText(url).then(() => setCopied(true), () => undefined); }} data-testid="phone-copy"
                className="hit-44v flex items-center gap-2 self-start rounded-md px-2.5 py-1.5 text-[13px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05]">
                {copied ? <Check size={14} aria-hidden className="text-accent" /> : <Copy size={14} aria-hidden />}<span aria-live="polite">{copied ? "Copied" : "Copy the link"}</span></button>
            </> : <>
              <p data-testid="phone-before">Your phone needs a link to this machine. Anyone who has the link can open it. {machine.saved ? "It works until you press Stop sharing." : `Only the machine is stored, nothing about you, and it can be deleted after ${files?.days ?? 60} days.`}</p>
              <button onClick={make} disabled={busy} autoFocus data-testid="phone-make" className="flex h-11 items-center justify-center gap-2 self-start rounded-lg bg-accent px-5 text-[15px] font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-60">
                {busy && <Loader2 size={16} aria-hidden className="animate-spin" />}{busy ? "Making the link…" : "Make the link"}</button>
            </>}
          {error && <p role="alert" data-testid="phone-error" className="rounded-lg bg-[#2a1a17] px-3 py-2 text-[13px] leading-snug text-red-200">{error}</p>}
        </div>
      </div>
    </dialog>
  );
}

/** Its size, and what it does there and how fast next to the real one. */
export function Facts({ files, className }: { files: TableFiles | null; className?: string }) {
  if (!files) return null;
  return <p className={clsx("text-[13px] text-slate-400", className)} data-testid="table-facts"><span className="tabular-nums text-slate-200">{sizeOf(files)}.</span> {files.says ?? `It stands still there. ${files.still ?? ""}`}</p>;
}
