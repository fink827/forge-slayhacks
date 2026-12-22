"use client";
import Link from "next/link";
import clsx from "clsx";
import { AlertTriangle } from "lucide-react";
import { giveRequest } from "@/lib/handoff";

/** "The motor isn't screwed to anything yet", with a request that comes with a base for it. No check fails for this. */
export default function LooseMotor({ ask, className, id }: { ask: string | null; className?: string; id: string }) {
  return (
    <p data-testid={id} className={clsx("flex items-start gap-2 leading-snug text-amber-100", className)}>
      <AlertTriangle size={14} aria-hidden className="mt-0.5 shrink-0 text-amber-300" />
      <span>The motor isn&apos;t screwed to anything yet, so it would turn as well.{" "}
        {ask ? <>Ask for: <Link href="/" onClick={() => giveRequest(ask)} className="text-accent-soft underline underline-offset-2 hover:text-slate-50">&ldquo;{ask}&rdquo;</Link></>
          : "Fix it to a base before you run it."}</span>
    </p>
  );
}
