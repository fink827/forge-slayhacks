"use client";
import { useEffect, useRef } from "react";
import clsx from "clsx";
import Soft from "@/components/Soft";

/** A machine's picture, with room for the moving one to take its place (live.ts). */
export default function LivePicture({ id, live, eager, className, watch }: {
  id: string; live: boolean; eager?: boolean; className: string; watch: (id: string, slot: HTMLElement) => (() => void) | undefined;
}) {
  const slot = useRef<HTMLSpanElement>(null);
  useEffect(() => (slot.current ? watch(id, slot.current) : undefined), [id, watch]);
  return (
    <span ref={slot} data-slot data-live={live || undefined} className={clsx("relative block overflow-hidden rounded-xl bg-panel ring-1 transition group-hover:ring-white/25", className)}>
      <Soft src={`/made/${id}.webp`} width={960} height={640} alt="" loading={eager ? "eager" : "lazy"} className={clsx("block aspect-[3/2] h-auto w-full", live && "invisible")} />
    </span>
  );
}
