"use client";
import { useMemo } from "react";
import { qr } from "@/lib/qr";

/** The address as a code for a phone's camera, black on white with the light border a reader needs. Also a link. */
export default function QrCode({ url, className }: { url: string; className?: string }) {
  const [d, n] = useMemo(() => {
    const m = qr(url);
    return [m.map((row, r) => row.map((on, c) => (on ? `M${c + 4} ${r + 4}h1v1h-1z` : "")).join("")).join(""), m.length + 8] as const;
  }, [url]);
  return (
    <a href={url} target="_blank" rel="noreferrer" data-testid="qr" aria-label="The link in this code" className={className}>
      <svg viewBox={`0 0 ${n} ${n}`} role="img" aria-label="QR code: point your phone's camera at it" shapeRendering="crispEdges" className="block h-full w-full rounded-[3px] bg-white"><path d={d} fill="#000" /></svg>
    </a>
  );
}
