"use client";
import { useEffect, useState } from "react";
import { ChevronRight, Crosshair } from "lucide-react";
import clsx from "clsx";
import { howOf, type PartSizes, type SizeKind, type SizeWhy } from "@/lib/how";
import type { SysSpec } from "@/lib/systems";
import { Words } from "./HowItWorks";

/** The reason in a word or two, so the list can be read without opening a line. */
const SHORT: Record<SizeKind, string> = {
  asked: "you asked", differs: "not as asked", unsure: "maybe asked", linked: "follows", default: "usual size", design: "design choice", fit: "has to fit", bought: "as sold",
};

/** Why each size of a part is what it is. */
export default function WhySize({ part, spec, request, showing, onShow }: {
  part: string; spec: SysSpec; request: string | null; showing: string | null; onShow: (key: string, label: string, parts: string[]) => void;
}) {
  const [got, setGot] = useState<{ spec: SysSpec; sizes: PartSizes | null; error?: boolean } | null>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let live = true;
    howOf(spec, request).then((h) => { if (live) setGot({ spec, sizes: h.sizes[part] ?? null }); }, () => { if (live) setGot({ spec, sizes: null, error: true }); });
    return () => { live = false; };
  }, [spec, request, part, again]);
  const now = got?.spec === spec ? got : null;
  if (now && !now.error && !now.sizes) return null;
  return (
    <section className="mt-3 rounded-lg bg-white/[0.03] px-2.5 py-2 ring-1 ring-white/[0.06]" aria-labelledby="why-head" data-testid="why-size">
      <h3 id="why-head" className="text-[13px] font-semibold text-slate-50">Why this size?</h3>
      {!now && <p role="status" className="mt-1 text-[12px] text-slate-400">Reading how the parts belong together…</p>}
      {now?.error && <p className="mt-1 text-[12px] text-slate-300">The reasons could not be read. <button onClick={() => { setGot(null); setAgain((n) => n + 1); }} className="text-accent underline-offset-2 hover:underline">Try again</button></p>}
      {now?.sizes && <>
        {now.sizes.intro && <p className="mt-1 text-[12px] leading-snug text-slate-300" data-testid="why-intro">{now.sizes.intro}</p>}
        <div className="mt-1 divide-y divide-white/[0.06]">
          {now.sizes.rows.map((r, i) => <Row key={`${r.label}-${i}`} r={r} first={!i} on={showing === `why-${part}-${i}`} onShow={() => onShow(`why-${part}-${i}`, `Changes with it`, [part, ...r.parts.filter((p) => p !== part)])} />)}
        </div>
        {now.sizes.words.length > 0 && <div className="mt-2 border-t border-white/[0.06] pt-2"><Words words={now.sizes.words} /></div>}
      </>}
    </section>
  );
}

function Row({ r, first, on, onShow }: { r: SizeWhy; first: boolean; on: boolean; onShow: () => void }) {
  return (
    <details className="group py-0.5" open={first} data-testid="why-row" data-param={r.param ?? undefined} data-kind={r.kind}>
      <summary className="hit-44v flex cursor-pointer list-none items-baseline gap-2 rounded py-1 text-[13px] hover:text-slate-50 [&::-webkit-details-marker]:hidden">
        <ChevronRight size={12} aria-hidden className="shrink-0 self-center text-slate-400 transition-transform group-open:rotate-90" />
        <span className="min-w-0 flex-1 text-slate-200">{r.label} <span className={clsx("whitespace-nowrap text-[11px]", r.kind === "asked" ? "text-emerald-300" : r.kind === "differs" ? "text-amber-200" : "text-slate-400")}>· {SHORT[r.kind]}</span></span>
        <span className="shrink-0 whitespace-nowrap font-mono text-slate-50">{r.value}</span>
      </summary>
      <div className="space-y-1 pb-1.5 pl-5 text-[12px] leading-snug text-slate-300">
        {r.why.map((w) => <p key={w}>{w}</p>)}
        {r.note && <p className="text-slate-400">The design&apos;s own note: &ldquo;{r.note}&rdquo;</p>}
        {r.follow && <p data-testid="why-follow">{r.kind === "bought" ? "With another model, these follow" : "When it changes, these follow"}: {r.follow}.{" "}
          <button onClick={onShow} aria-pressed={on} data-testid="why-show" className={clsx("hit-44v inline-flex items-center gap-1 underline-offset-2 hover:underline", on ? "text-slate-50" : "text-accent-soft")}><Crosshair size={11} aria-hidden />{on ? "Showing them" : "Show them"}</button></p>}
      </div>
    </details>
  );
}
