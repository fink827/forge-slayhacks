"use client";
import { Check, ImageUp, Loader2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { startBusy, startOpen } from "@/lib/store/current";
import { useForge } from "@/lib/store";
import { errOf, LS_KEY, lsSet } from "@/lib/store/util";
import { providerById, providersOf, shortName } from "@/lib/llm";
import { shrink, sketchApi, type SketchAbout, type SketchField, type SketchProposal, type SketchValue } from "@/lib/sketch";
import ApiKeySettings from "./ApiKeySettings";

const MM: Record<string, number> = { mm: 1, cm: 10, in: 25.4 };
const num = (v: number) => String(+v.toFixed(4));

interface Row { text: string; confirmed: boolean; edited: boolean; from: SketchValue | null }
const rowsOf = (fields: SketchField[], p: SketchProposal | null): Record<string, Row> =>
  Object.fromEntries(fields.map((f) => {
    const from = p?.fields.find((v) => v.name === f.name) ?? null;
    return [f.name, { text: from?.value == null ? "" : num(from.value), confirmed: false, edited: false, from }];
  }));
const valueOf = (r: Row | undefined) => {
  const t = (r?.text ?? "").trim().replace(",", ".");
  return t !== "" && Number.isFinite(Number(t)) ? Number(t) : null;
};

function Source({ row }: { row: Row }) {
  if (row.edited) return <span className="text-sky-300">your value</span>;
  const s = row.from?.source ?? "missing";
  if (s === "read") return <span className="text-emerald-300">read: “{row.from!.written}”</span>;
  if (s === "drawn") return <span className="text-slate-300">seen in the drawing</span>;
  if (s === "assumed") return <span className="text-amber-300">assumed, not read</span>;
  if (s === "absent") return <span className="text-slate-400">none seen</span>;
  return <span className="text-amber-300">missing: fill it in</span>;
}

/** A hand sketch → what a vision model read → the user confirms every value → the CAD kernel builds it.
 *  The picture stays in this page's memory and goes out only when the user presses Send. */
export default function SketchCard() {
  const { health, userKey, keyProvider, busy } = useForge();
  const [about, setAbout] = useState<SketchAbout | null>(null);
  const [open, setOpen] = useState(false);
  const [pic, setPic] = useState<{ blob: Blob; url: string } | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<{ message: string; errors: string[] } | null>(null);
  const [got, setGot] = useState<SketchProposal | null>(null);
  const [kindId, setKindId] = useState("");
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [unit, setUnit] = useState<string | null>(null);  // what the user said, when no unit is written
  const run = useRef<AbortController | null>(null);

  useEffect(() => { sketchApi.about().then(setAbout).catch(() => {}); return () => run.current?.abort(); }, []);
  useEffect(() => () => { if (pic) URL.revokeObjectURL(pic.url); }, [pic]);

  if (!about) return null;  // a server without this feature
  const provider = userKey ? providerById(health, keyProvider) : null;
  const ready = userKey ? about.providers.includes(keyProvider) : about.server;
  const reader = provider ? shortName(provider) : "this server's model";
  const able = providersOf(health).filter((p) => about.providers.includes(p.id)).map(shortName).join(", ");
  // the key box under the sentence offers every provider, so the sentence names the ones that cannot read a picture too
  const unable = providersOf(health).filter((p) => !about.providers.includes(p.id)).map(shortName);
  const others = unable.length > 1 ? `${unable.slice(0, -1).join(", ")} and ${unable[unable.length - 1]}` : unable[0];
  const kind = about.kinds.find((k) => k.id === kindId);
  const shown = kind?.fields.filter((f) => !f.needs.length || f.needs.some((n) => valueOf(rows[n]))) ?? [];
  const askUnit = !!got?.unit_assumed && kindId === got.kind && shown.some((f) => f.type === "length" && rows[f.name]?.from?.raw != null && !rows[f.name].from!.own_unit);
  const left = shown.filter((f) => !rows[f.name]?.confirmed || valueOf(rows[f.name]) === null).length;
  const openRead = shown.filter((f) => !rows[f.name]?.confirmed && rows[f.name]?.from?.source === "read");

  const clear = () => { run.current?.abort(); setReading(false); setError(null); setGot(null); setKindId(""); setRows({}); setUnit(null); };
  const choose = async (f: File) => {
    clear();
    setPic(null);
    try {
      const blob = await shrink(f);
      setPic({ blob, url: URL.createObjectURL(blob) });
    } catch (e) { setError(errOf(e)); }
  };
  const pickKind = (id: string, p: SketchProposal | null) => {
    setKindId(id);
    setRows(rowsOf(about.kinds.find((k) => k.id === id)?.fields ?? [], p && p.kind === id ? p : null));
  };
  const read = async () => {
    if (!pic) return;
    clear();
    const ctl = new AbortController();
    run.current = ctl;
    setReading(true);
    try {
      const p = await sketchApi.read(pic.blob, ctl.signal);
      if (ctl.signal.aborted) return;
      setGot(p);
      pickKind(p.kind ?? "", p);
    } catch (e) { if (!ctl.signal.aborted) setError(errOf(e)); }
    if (!ctl.signal.aborted) setReading(false);
  };
  const example = async () => {
    clear();
    const ctl = new AbortController();
    run.current = ctl;
    try {
      const { picture, proposal } = await sketchApi.example();
      if (ctl.signal.aborted) return;
      setPic({ blob: picture, url: URL.createObjectURL(picture) });
      setGot(proposal);
      pickKind(proposal.kind ?? "", proposal);
    } catch (e) { if (!ctl.signal.aborted) setError(errOf(e)); }
  };
  const edit = (name: string, text: string) =>
    setRows((r) => ({ ...r, [name]: { ...r[name], text, edited: true, confirmed: valueOf({ ...r[name], text }) !== null } }));
  const confirm = (names: string[], on = true) =>
    setRows((r) => ({ ...r, ...Object.fromEntries(names.map((n) => [n, { ...r[n], confirmed: on && valueOf(r[n]) !== null }])) }));
  const pickUnit = (u: string) => {  // the same numbers in another unit: they need a fresh look
    setUnit(u);
    setRows((r) => Object.fromEntries(Object.entries(r).map(([n, x]) =>
      [n, x.from?.raw != null && !x.from.own_unit && !x.edited ? { ...x, text: num(x.from.raw * MM[u]), confirmed: false } : x])));
  };
  const build = async () => {
    if (!kind || useForge.getState().busy) return;
    setError(null);
    const latest = startOpen();
    const line = startBusy(useForge.setState, { kind: "build", label: "Building the part you confirmed" });
    useForge.setState({ error: null });
    try {
      const { project, build } = await sketchApi.build({
        kind: kind.id, values: Object.fromEntries(shown.map((f) => [f.name, valueOf(rows[f.name])])), confirmed: shown.filter((f) => rows[f.name].confirmed).map((f) => f.name),
        corrected: shown.filter((f) => rows[f.name].from?.value != null && rows[f.name].edited && valueOf(rows[f.name]) !== rows[f.name].from!.value).length,
        read_by: got ? `${got.read_by.label} (${got.read_by.model}${got.recorded ? `, recorded ${got.recorded}` : ""})` : "",
      });
      if (latest()) {
        useForge.setState({ project, build, hidden: {}, rightTab: "assistant", selection: null, measure: [] });
        lsSet(LS_KEY, project.id);
        useForge.getState().requestView("fit");
      }
      await useForge.getState().refreshLists();
    } catch (e) { setError(errOf(e)); }
    line.done();
  };

  const button = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-on-accent hover:bg-accent-hover disabled:bg-white/[0.07] disabled:text-slate-500";
  const field = "w-full min-w-0 rounded-md bg-ground px-2 py-1 text-right font-mono text-[13px] text-slate-100 ring-1 ring-white/[0.08] outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
  return (
    <div className={clsx("min-w-0 max-w-full", open && "basis-full")} data-testid="sketch-card">
      {!open && (
        <button onClick={() => setOpen(true)} disabled={!!busy}
          className="flex w-fit items-center gap-2 rounded-md px-3 py-2 text-left text-[13px] font-medium text-slate-200 ring-1 ring-white/10 transition-colors hover:bg-white/[0.06] disabled:opacity-40">
          <ImageUp size={15} className="shrink-0 text-accent-soft" />Start from a sketch
        </button>
      )}
      {open && (
        <div className="rounded-lg bg-white/[0.03] p-3 text-[13px] text-slate-300 ring-1 ring-white/[0.08]">
          <div className="flex items-baseline gap-2">
            <h2 className="font-medium text-slate-100">Start from a sketch</h2>
            <button onClick={() => { clear(); setPic(null); setOpen(false); }} className="ml-auto text-slate-500 hover:text-slate-200" aria-label="Close the sketch card"><X size={13} /></button>
          </div>
          <p className="mt-1 text-[12px] leading-snug text-slate-400">
            Photograph a hand sketch with its dimensions written on it. An AI model copies the numbers, you check each one, and only then
            FORGE builds the part. It can read: {about.kinds.map((k) => k.label).join("; ")}.
          </p>
          {!got?.recorded && (
            <button onClick={example} disabled={reading || !!busy} data-testid="sketch-example" className="mt-1.5 text-[12px] text-slate-300 underline hover:text-slate-50 disabled:opacity-40">
              Try an example without a key (a recorded AI answer; the check and the build are live)
            </button>
          )}
          {!ready && (
            <div className="mt-2 border-t border-white/[0.06] pt-2" data-testid="sketch-needs-key">
              <p className="mb-1.5 text-[12px] text-amber-200">
                {userKey ? `Pictures are not supported with ${reader} here. Use a key for one of: ${able}.`
                  : able ? `Reading a picture needs your own AI key (${able}). Google Gemini has a free tier.${unable.length
                    ? ` ${others} ${unable.length > 1 ? "are" : "is"} in the list below too, but FORGE cannot send ${unable.length > 1 ? "them" : "it"} a picture.` : ""}`
                    : "This server does not accept AI keys, so it can't read pictures."}
              </p>
              {!userKey && able && <ApiKeySettings compact />}
            </div>
          )}
          {ready && (
            <label className={clsx("mt-2 flex w-fit cursor-pointer items-center gap-2 rounded-md px-3 py-1.5 font-medium text-slate-200 ring-1 ring-white/10 focus-within:ring-2 focus-within:ring-accent-soft hover:bg-white/[0.06]", (reading || !!busy) && "pointer-events-none opacity-40")}>
              <ImageUp size={14} className="text-accent-soft" />{pic ? "Choose another picture" : "Choose or take a picture"}
              <input type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif" className="sr-only" data-testid="sketch-file" disabled={reading || !!busy}
                onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void choose(f); }} />
            </label>
          )}
          {error && (
            <div role="alert" data-testid="sketch-error" className="mt-2 rounded-md bg-red-500/10 p-2 text-[12px] text-red-200 ring-1 ring-red-500/20">
              {error.message}{error.errors.length > 0 && error.errors[0] !== error.message && <ul className="mt-1 list-disc pl-4">{error.errors.map((x) => <li key={x}>{x}</li>)}</ul>}
            </div>
          )}
          {pic && (
            <div className={clsx("mt-3 grid gap-3", got && "md:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]")}>
              {/* eslint-disable-next-line @next/next/no-img-element -- a local blob, nothing to optimise */}
              <img src={pic.url} alt={got?.recorded ? "Example sketch of a round flange" : "Your sketch"} className={clsx("w-full rounded-md object-contain ring-1 ring-white/10", got ? "max-h-[420px] md:sticky md:top-2" : "max-h-72")} />
              {!got && ready && (
                <div>
                  <p className="text-[12px] leading-snug text-slate-400" data-testid="sketch-consent">
                    Send passes this picture through the FORGE server to {reader}. FORGE does not keep it, and the photo&apos;s location and other
                    metadata are already removed. {provider?.free_tier}
                  </p>
                  <button onClick={read} disabled={reading || !!busy} data-testid="sketch-send" className={clsx(button, "mt-2 flex items-center gap-2")}>
                    {reading && <Loader2 size={13} className="animate-spin" />}{reading ? `${reader} is reading it…` : `Send to ${reader}`}
                  </button>
                </div>
              )}
              {got && (
                <div data-testid="sketch-form">
                  {got.recorded
                    ? <p className="text-[12px] text-slate-300" data-testid="sketch-recorded"><b>Recording.</b> {got.read_by.label} · {got.read_by.model} gave this answer to this computer-drawn sketch on {got.recorded}. No AI is running now. The form and the build are live.</p>
                    : <p className="text-[12px] text-slate-400">Read by {got.read_by.label} · {got.read_by.model}. AI misreads numbers: compare each one with your sketch.</p>}
                  {!got.kind && <p className="mt-1 text-amber-200" data-testid="sketch-no-fit">This picture doesn&apos;t fit a part type FORGE can read. {got.reason && <>The model says: “{got.reason}”</>}</p>}
                  <label className="mt-2 flex items-center gap-2">Part type
                    <select value={kindId} onChange={(e) => pickKind(e.target.value, got)} data-testid="sketch-kind"
                      className="min-w-0 flex-1 rounded-md bg-ground px-2 py-1 text-slate-100 ring-1 ring-white/[0.08] outline-none focus-visible:ring-2 focus-visible:ring-accent-soft">
                      <option value="">{got.kind ? "Choose…" : "None of these (or choose one yourself)"}</option>
                      {about.kinds.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
                    </select>
                  </label>
                  {askUnit && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-amber-200" role="group" aria-label="Unit of the sketch" data-testid="sketch-unit">
                      No unit was read. The numbers are in
                      {["mm", "cm", "in"].map((u) => (
                        <button key={u} onClick={() => pickUnit(u)} aria-pressed={unit === u}
                          className={clsx("rounded px-2 py-0.5 ring-1", unit === u ? "bg-accent text-on-accent ring-accent" : "text-slate-200 ring-white/15 hover:bg-white/[0.06]")}>{u}</button>
                      ))}
                    </div>
                  )}
                  <div className="mt-2 divide-y divide-white/[0.06]">
                    {shown.map((f) => {
                      const r = rows[f.name];
                      return (
                        <div key={f.name} className="grid grid-cols-[minmax(0,1fr)_92px_28px] items-center gap-2 py-1.5" data-testid={`sketch-row-${f.name}`}>
                          <label htmlFor={`sketch-${f.name}`} title={f.hint} className="min-w-0">
                            <span className="block text-slate-200">{f.label}{f.type === "length" && <span className="text-slate-500"> mm</span>}</span>
                            <span className="block break-words text-[11px]"><Source row={r} /></span>
                          </label>
                          {f.type === "yesno" ? (
                            <select id={`sketch-${f.name}`} value={r.text} onChange={(e) => edit(f.name, e.target.value)} className={field}>
                              {r.text === "" && <option value="">?</option>}<option value="0">No</option><option value="1">Yes</option>
                            </select>
                          ) : <input id={`sketch-${f.name}`} value={r.text} inputMode="decimal" onChange={(e) => edit(f.name, e.target.value)} className={field} />}
                          <button onClick={() => confirm([f.name], !r.confirmed)} disabled={valueOf(r) === null} aria-pressed={r.confirmed} aria-label={`Confirm ${f.label}`}
                            className={clsx("grid h-7 w-7 place-items-center rounded-md ring-1 disabled:opacity-30", r.confirmed ? "bg-emerald-500/20 text-emerald-300 ring-emerald-500/40" : "text-slate-500 ring-white/15 hover:text-slate-200")}>
                            <Check size={14} />
                          </button>
                        </div>
                      );
                    })}
                  </div>
                  {openRead.length > 1 && (!askUnit || unit) && (
                    <button onClick={() => confirm(openRead.map((f) => f.name))} data-testid="sketch-confirm-read" className="mt-1 text-[12px] text-slate-300 underline hover:text-slate-50">
                      The {openRead.length} values marked read all match {got.recorded ? "the" : "my"} sketch
                    </button>
                  )}
                  {got.unreadable.length > 0 && <p className="mt-2 text-[12px] text-amber-200/90">The model could not read: {got.unreadable.join("; ")}</p>}
                  {got.not_included.length > 0 && <p className="mt-1 text-[12px] text-amber-200/90" data-testid="sketch-not-included">Also in the picture, not used for the part: {got.not_included.join("; ")}</p>}
                  {kind && (
                    <>
                      <p className="mt-2 text-[11px] leading-snug text-slate-500">{kind.plain} PLA to start with; change the material afterwards.</p>
                      <button onClick={build} disabled={!!busy || left > 0 || (askUnit && !unit)} data-testid="sketch-build" className={clsx(button, "mt-2")}>
                        {askUnit && !unit ? "Choose the unit first" : left > 0 ? `${left} value${left === 1 ? "" : "s"} left to confirm` : "Build this part"}
                      </button>
                    </>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
