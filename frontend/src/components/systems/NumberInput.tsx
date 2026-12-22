"use client";
import { useEffect, useState } from "react";
import { fmtVal } from "@/lib/systems";

/** A number the user can type over. It is committed (Enter or leaving the field) only after they
 *  typed something: the rounded text it shows is never sent back as a new value by itself. */
export default function NumberInput({ id, value, unit, title, whole, disabled, onCommit }: {
  id: string; value: number; unit?: string; title?: string; whole?: boolean; disabled: boolean; onCommit: (v: number) => void;
}) {
  const [txt, setTxt] = useState(fmtVal(value));
  const [typed, setTyped] = useState(false);
  const [bad, setBad] = useState<string | null>(null);
  useEffect(() => { setTxt(fmtVal(value)); setTyped(false); }, [value, disabled]);
  const leave = () => {
    const n = whole ? Math.round(Number(txt)) : Number(txt);
    if (typed && (txt.trim() === "" || !Number.isFinite(n))) setBad(txt.trim() ? `“${txt.trim()}” is not a number.` : "Needs a number.");
    else if (typed && Math.abs(n - value) > 1e-9) { onCommit(n); return; }   // the text stays until the answer is in
    setTxt(fmtVal(value)); setTyped(false);
  };
  return (
    <div className="min-w-0">
      <div className="flex items-center rounded-md bg-ground ring-1 ring-white/[0.08] focus-within:ring-accent/50">
        <input id={id} value={txt} disabled={disabled} inputMode="decimal" title={title}
          aria-invalid={!!bad} aria-describedby={bad ? `${id}-bad` : undefined}
          onBlur={leave}
          onChange={(e) => { setTxt(e.target.value); setTyped(true); setBad(null); }}
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
          className="w-full min-w-0 bg-transparent px-2 py-1 text-right font-mono text-[13px] text-slate-100 outline-none disabled:opacity-50" />
        {unit && <span className="pr-2 text-[11px] text-slate-500">{unit}</span>}
      </div>
      {bad && <p role="alert" id={`${id}-bad`} data-testid="sys-bad-number" className="mt-0.5 break-words text-right text-[11px] leading-snug text-red-300">{bad}</p>}
    </div>
  );
}
