"use client";
import { useCallback, useEffect, useRef, useState, type FocusEvent, type PointerEvent } from "react";
import { LOOKS } from "@/lib/made";
import type { Stage } from "@/lib/stage";
import { systems } from "@/lib/systems";

/** Sent to the page when one of these machines starts or stops, so that nothing else moves beside it (components/home/Stage.tsx). */
export const RUNS = "forge:machine-runs";
const runs = (on: boolean) => window.dispatchEvent(new CustomEvent(RUNS, { detail: on }));

/** One machine at a time moves in the place of its picture: one canvas, carried from picture to picture, with the front page's 3D code,
 *  the same view as the picture and the motion FORGE worked out from the machine, so that nothing jumps. A mouse or the keyboard picks
 *  it; where there is nothing to point with, the machine in the middle of the screen. Nothing is fetched until then (on a phone,
 *  not before the first scroll), and with reduced
 *  motion the pictures stay. A machine with nothing that moves is turned a little from side to side. */
export function useLive() {
  const [at, setAt] = useState<string | null>(null);
  const engine = useRef<{ s: Stage; canvas: HTMLCanvasElement } | null>(null);
  const turn = useRef(0);         // counts what was picked: an answer that comes late is for nobody
  const timer = useRef(0);
  const on = useRef<HTMLElement | null>(null);      // the picture it was picked for

  const leave = useCallback(() => {
    turn.current++; window.clearTimeout(timer.current); setAt(null); on.current = null;
    const e = engine.current;
    if (e?.canvas.isConnected) { e.s.pause(); e.canvas.remove(); runs(false); }
  }, []);

  const enter = useCallback((id: string, slot: HTMLElement, wait = 120) => {
    leave();
    const mine = ++turn.current, here = () => turn.current === mine;
    on.current = slot;
    timer.current = window.setTimeout(async () => {
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      try {
        const { Stage } = await import("@/lib/stage");
        if (!here()) return;
        if (!engine.current) {
          const canvas = document.createElement("canvas");
          canvas.setAttribute("aria-hidden", "true");
          canvas.setAttribute("data-testid", "made-canvas");
          canvas.className = "pointer-events-none absolute inset-0 h-full w-full";
          engine.current = { canvas, s: new Stage(canvas, LOOKS, { onShown: () => undefined }, "/made/") };
          engine.current.s.bare = true;
        }
        const { s, canvas } = engine.current;
        await s.show(id, true);
        if (!here()) return;
        s.again();
        const { width: w, height: h } = slot.getBoundingClientRect(), [dx, dy] = LOOKS[id].at ?? [0, 0];
        s.place(w, h, { x: dx * w, y: dy * h, w, h }, Math.min(window.devicePixelRatio, 2));
        (canvas as HTMLCanvasElement & { __forgeStage?: Stage }).__forgeStage = s;       // read by the browser tests
        slot.append(canvas);
        s.play(); setAt(id); runs(true);
      } catch { /* no WebGL or no file: the picture stays */ }
    }, wait);
  }, [leave]);

  /** For the link round a picture (the picture is the element marked data-slot in it). A finger is not a mouse: it only scrolls. */
  const point = useCallback((id: string) => {
    const start = (link: HTMLElement) => {
      const slot = link.querySelector<HTMLElement>("[data-slot]");
      if (!slot) return;
      systems.made(id).catch(() => undefined);      // so that a click opens it at once
      enter(id, slot);
    };
    return {
      onPointerEnter: (e: PointerEvent<HTMLElement>) => { if (e.pointerType === "mouse") start(e.currentTarget); },
      onPointerLeave: (e: PointerEvent<HTMLElement>) => { if (e.pointerType === "mouse") leave(); },
      onFocus: (e: FocusEvent<HTMLElement>) => { if (e.currentTarget.matches(":focus-visible")) start(e.currentTarget); },
      onBlur: leave,
    };
  }, [enter, leave]);

  /** Where nothing can be pointed at: watches the middle of the screen for this picture. Returns how to stop watching. */
  const watched = useRef(new Map<Element, string>());
  const middle = useRef<IntersectionObserver | null>(null);
  const scrolled = useRef(false);     // the page as it first arrives fetches nothing more: watching starts with the first scroll
  useEffect(() => {
    const first = () => { scrolled.current = true; watched.current.forEach((_, slot) => middle.current?.observe(slot)); };
    window.addEventListener("scroll", first, { once: true, passive: true });
    return () => window.removeEventListener("scroll", first);
  }, []);
  const watch = useCallback((id: string, slot: HTMLElement) => {
    const saves = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData;
    if (!window.matchMedia("(hover: none)").matches || saves) return undefined;
    middle.current ??= new IntersectionObserver((seen) => {
      for (const e of seen) {
        const el = e.target as HTMLElement, m = watched.current.get(el);
        if (m && e.isIntersecting) enter(m, el, 300);         // not while the page is flung past
        else if (on.current === el) leave();
      }
    }, { rootMargin: "-45% 0px -45% 0px" });
    watched.current.set(slot, id);
    if (scrolled.current) middle.current.observe(slot);
    return () => { middle.current?.unobserve(slot); watched.current.delete(slot); if (on.current === slot) leave(); };
  }, [enter, leave]);

  useEffect(() => () => {
    window.clearTimeout(timer.current); turn.current++; middle.current?.disconnect(); middle.current = null;
    if (engine.current?.canvas.isConnected) runs(false);
    engine.current?.s.dispose(); engine.current?.canvas.remove(); engine.current = null;
  }, []);
  return { at, point, watch };
}
