"use client";
import { useEffect, useState } from "react";
import clsx from "clsx";
import { api } from "@/lib/api";
import type { Spec } from "@/lib/types";
import { TemplateIcon } from "./TemplateIcon";

// Thumbnails are immutable per key (a project's head version, or a spec), so cache them for the session.
const cache = new Map<string, Promise<string | null>>();

function load(key: string, fetcher: () => Promise<string>): Promise<string | null> {
  let p = cache.get(key);
  if (!p) {
    p = fetcher().then((svg) => `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`).catch(() => null);
    cache.set(key, p);
  }
  return p;
}

/** Isometric hidden-line thumbnail rendered by the CAD kernel; falls back to the template icon. */
export default function Thumb({ cacheKey, projectId, versionId, spec, template, className }: {
  cacheKey: string | null; projectId?: string; versionId?: string | null; spec?: Spec; template: string; className?: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setSrc(null);
    if (!cacheKey) return;
    const f = projectId && versionId ? () => api.projectThumbnail(projectId, versionId)
      : spec ? () => api.specThumbnail(spec) : null;
    if (!f) return;
    load(cacheKey, f).then((s) => { if (live) setSrc(s); });
    return () => { live = false; };
  }, [cacheKey, projectId, versionId, spec]);
  return (
    <div className={clsx("flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-ground ring-1 ring-white/[0.07]", className)}>
      {src
        // eslint-disable-next-line @next/next/no-img-element -- inline data: SVG, nothing to optimise
        ? <img src={src} alt="" data-thumb className="h-full w-full p-0.5" draggable={false} />
        : <TemplateIcon id={template} size={15} className="text-slate-600" />}
    </div>
  );
}
