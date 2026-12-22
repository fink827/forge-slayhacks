"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";

type Near = { found: boolean; machines: { id: string; name: string }[] };
/** Machines the model did design that come nearest to the request, each one click away: after a "no", or when what was made
 *  is not what was asked. `title` replaces the line above them; `n` how many. */
export default function Closest({ request, large, title, n = 3 }: { request: string; large: boolean; title?: string; n?: number }) {
  const [near, setNear] = useState<Near | null>(null);
  useEffect(() => { let on = true; void import("@/lib/made").then((m) => on && setNear(m.closest(request, n)), () => {}); return () => { on = false; }; }, [request, n]);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => { if (near && !title) list.current?.scrollIntoView({ block: "nearest" }); }, [near, title]);
  if (!near) return null;
  const To = large ? Link : "a";
  return (
    <div ref={list} className={clsx(!title && "mt-3 border-t border-white/10 pt-2.5")} data-testid="own-closest">
      <p className={title ? "font-medium text-slate-50" : "text-[12px] text-slate-400"}>{title ?? (near.found ? "The closest it has designed:" : "Some it has designed:")}</p>
      <ul className={clsx("mt-2 grid", n === 1 ? "grid-cols-2" : "grid-cols-3", large ? "gap-2.5" : "gap-2")}>
        {near.machines.map((m) => (
          <li key={m.id}>
            {/* on the machine page itself the address alone changes nothing, so there the page is loaded anew */}
            <To href={`/systems?made=${encodeURIComponent(m.id)}`} className="group block rounded-md text-[12px] leading-tight text-slate-300 hover:text-slate-50">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={`/made/${m.id}.webp`} width={960} height={640} alt="" className="aspect-[3/2] h-auto w-full rounded-md object-cover ring-1 ring-white/10 group-hover:ring-white/30" />
              <span className="mt-1.5 block">{m.name}</span>
            </To>
          </li>))}
      </ul>
    </div>
  );
}
