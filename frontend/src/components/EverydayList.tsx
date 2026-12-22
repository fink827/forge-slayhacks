"use client";
import { ChevronDown, Shuffle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useForge } from "@/lib/store";

type List = Awaited<ReturnType<typeof api.everyday>>;
let kept: List | null = null;   // the list is fixed for a server: one request per page load

/** Every everyday object FORGE makes from its own rules (backend routes/everyday.py), by group. One click sends the request. */
export default function EverydayList({ title, short = false }: { title?: string; short?: boolean }) {
  const { busy, ask } = useForge();
  const open = useForge((s) => !!s.build);
  const [list, setList] = useState<List | null>(kept);
  const [all, setAll] = useState(!short);
  const firstNew = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (short && all) firstNew.current?.focus();
  }, [short, all]);
  useEffect(() => {
    if (kept) return;
    let here = true;
    api.everyday().then((l) => { kept = l; if (here) setList(l); }).catch(() => {});   // without it the page is as before
    return () => { here = false; };
  }, []);
  if (!list) return null;
  return (
    <div data-testid="everyday-list" className={title ? "mt-10 sm:mt-12" : "mt-3"}>
      <div className="flex flex-wrap items-center gap-x-3">
        {title && <h2 className="text-[19px] font-semibold tracking-[-0.01em] text-slate-50 sm:text-[22px]">{title}</h2>}
        <button type="button" disabled={!!busy} onClick={() => ask("surprise me")}
          className="hit-44v flex items-center gap-1 rounded-md px-1 py-1 text-[12px] text-slate-400 hover:text-slate-200 disabled:opacity-40">
          <Shuffle size={12} />Surprise me
        </button>
      </div>
      {(all ? list.groups : list.groups.slice(0, 2)).map((g, group) => (
        <div key={g.label} role="group" aria-label={g.label} className="mt-2.5">
          <p aria-hidden className="text-[12px] text-slate-400">{g.label}</p>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {g.items.map((t, item) => (
              // "a new …": with a part open, this starts another one
              <button key={t.id} ref={group === 2 && item === 0 ? firstNew : undefined} type="button" disabled={!!busy} title={t.prompt} onClick={() => ask(open ? t.prompt.replace(/^an? /, "a new ") : t.prompt)}
                className="min-h-7 rounded-md px-2 py-1 text-[12px] text-slate-300 ring-1 ring-white/10 transition-colors hover:bg-white/[0.06] hover:text-slate-50 disabled:opacity-40 max-md:min-h-11">{t.label}</button>
            ))}
          </div>
        </div>
      ))}
      {!all && (
        <button type="button" onClick={() => setAll(true)} className="hit-44v mt-1 flex items-center gap-1 px-1 py-2 text-[12px] text-slate-400 hover:text-slate-200">
          <ChevronDown size={13} />See all {list.count}
        </button>
      )}
    </div>
  );
}
