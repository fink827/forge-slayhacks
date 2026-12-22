"use client";

import { useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";

/** A part of the page that waits to be asked for: nothing inside is made until it is first opened. */
export default function Fold({ summary, children }: { summary: string; children: ReactNode }) {
  const [opened, setOpened] = useState(false);
  return (
    <details className="group" data-testid="learned-fold" onToggle={(e) => { if (e.currentTarget.open) setOpened(true); }}>
      <summary className="inline-flex min-h-11 cursor-pointer list-none items-center gap-1.5 rounded-md text-[14px] font-semibold text-accent-soft hover:text-slate-50 [&::-webkit-details-marker]:hidden">
        <ChevronRight size={15} aria-hidden className="transition-transform group-open:rotate-90 motion-reduce:transition-none" />{summary}
      </summary>
      {opened && <div className="mt-4">{children}</div>}
    </details>
  );
}
