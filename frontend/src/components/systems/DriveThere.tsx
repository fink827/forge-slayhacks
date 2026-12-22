"use client";
import { useEffect, useRef, useState } from "react";
import { Copy, Download, Trash2, Undo2 } from "lucide-react";
import { ApiError } from "@/lib/api";
import { driveOf, heldPath, holdPath, PATH_LEGS, type DriveLeg, type DriveLegDone, type DriveProgram } from "@/lib/drive";
import { onFloor, type FloorPoint } from "@/lib/floor";
import { PlayClock } from "@/lib/playClock";
import type { SysSpec } from "@/lib/systems";

const REACH_MM = 1000;                 // how far from its start a path may go
const NEAR_MM = 20;                    // a tap nearer than this to where it ends is where it already is

const words = (l: DriveLegDone) =>
  [l.turn ? `turn ${l.turn > 0 ? "left" : "right"} ${Math.abs(l.turn)}°` : "", l.forward ? `drive ${l.forward} mm` : ""]
    .filter(Boolean).join(", ") || "stay";

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** "Drive it there": points tapped on the floor, or moves typed in, become the program's own turns and drives. The server
 *  writes the program and works out where its whole steps end; nothing is worked out here. */
export default function DriveThere({ spec, clock, still, onClock }: {
  spec: SysSpec; clock: PlayClock; still: boolean; onClock: (clock: PlayClock) => void;
}) {
  const [out, setOut] = useState<DriveProgram | null>(null);
  const [said, say] = useState("");
  const [copied, setCopied] = useState(false);
  const [mm, setMm] = useState("200");
  const [deg, setDeg] = useState("90");
  const busy = useRef(false);
  const asking = useRef<{ ahead: number; left: number } | null>(null);      // the point whose program is being written
  const now = useRef(clock);
  now.current = clock;

  // opened on a path pointed out before: its program, for the list and the two buttons
  useEffect(() => {
    let alive = true;
    const legs = heldPath(spec);
    if (legs.length) driveOf(spec, legs).then((a) => { if (alive && a.drive) setOut(a.drive); }, () => undefined);
    return () => { alive = false; };
  }, [spec]);

  /** The program for these legs, shown from where the last one had got to. */
  const show = async (legs: DriveLeg[], added: boolean, told: (done: DriveLegDone[]) => string) => {
    if (busy.current) return;
    busy.current = true;
    try {
      const got = (await driveOf(spec, legs)).drive;
      if (!got) return;
      const done = got.path ?? [];
      const last = done[done.length - 1];
      if (added && last && Math.hypot(last.end.ahead, last.end.left) > REACH_MM + 20) { say("Keep within 1 m of where it started."); return; }
      const was = now.current, next = new PlayClock(got.play);
      next.speed = was.speed;
      if (!legs.length) next.t = 0;
      else if (still || !added) next.t = next.play.total_s;
      // the moves before are the same ones: carry on; the first leg skips the three seconds the program waits
      else next.t = was.play.path ? Math.min(was.t, next.play.total_s) : next.play.moves[1].at;
      next.playing = !still && added && !next.done;
      holdPath(spec, legs);
      setOut(legs.length ? got : null);
      setCopied(false);
      onClock(next);
      say(told(done));
    } catch (e) {
      say(e instanceof ApiError ? e.message : "FORGE could not be reached.");
    } finally {
      busy.current = false;
      asking.current = null;
    }
  };

  const add = (leg: DriveLeg, legs: DriveLeg[]) => {
    if (legs.length > PATH_LEGS) { say(`A path has at most ${PATH_LEGS} moves. Undo one, or clear it.`); return; }
    void show(legs, true, (done) => {
      const l = done[done.length - 1];
      return `${done.length}: ${words(l)}.${"ahead" in leg && l.off_mm != null ? ` Stops ${l.off_mm} mm from your point.` : ""}`;
    });
  };

  const tapped = useRef<(p: FloorPoint | null) => void>(() => undefined);
  tapped.current = (p) => {
    if (!p) { say("That is the machine itself: click the floor beside it."); return; }
    const near = (q: { ahead: number; left: number }) => Math.hypot(p.ahead - q.ahead, p.left - q.left) < NEAR_MM;
    if (busy.current) {
      if (!asking.current || !near(asking.current)) say("Still adding the last one: click again in a moment.");
      return;                                                               // a double click adds one point
    }
    const legs = heldPath(spec), end = now.current.play.path?.at(-1) ?? { ahead: 0, left: 0 };
    if (Math.hypot(p.ahead, p.left) > REACH_MM) say("Keep within 1 m of where it started.");
    else if (!near(end)) { asking.current = p; add(p, [...legs, p]); }
    else if (!now.current.playing) say("It is already there.");             // on its way there, a second click says nothing
  };
  useEffect(() => onFloor((p) => tapped.current(p)), []);

  // a typed turn waits for its drive: the two make one move, as a tap does
  const typed = (turn: number, forward: number) => {
    const legs = heldPath(spec), last = legs.at(-1);
    const open = last && "turn" in last && !last.forward ? last : null;
    const sum = ((((open?.turn ?? 0) + turn + 180) % 360) + 360) % 360 - 180;
    const leg = { turn: sum === -180 ? 180 : sum, forward };
    add(leg, [...(open ? legs.slice(0, -1) : legs), leg]);
  };
  const whole = (text: string, max: number) => { const n = Number(text); return Number.isInteger(n) && n >= 1 && n <= max ? n : null; };
  const turnBy = (sign: 1 | -1) => { const n = whole(deg, 180); if (n) typed(sign * n, 0); else say("Degrees: a whole number from 1 to 180."); };
  const goBy = () => { const n = whole(mm, REACH_MM); if (n) typed(0, n); else say("Millimetres: a whole number from 1 to 1000."); };

  const legs = out?.path ?? [];
  const undo = () => show(heldPath(spec).slice(0, -1), false, (done) => (done.length ? `Took the last one back: ${done.length} left.` : "Back to the standard program."));
  const clear = () => show([], false, () => "Path cleared: back to the standard program.");
  const small = "hit-44v flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 text-[12px] text-slate-200 ring-1 ring-white/10 hover:bg-white/[0.05]";
  const field = "h-8 w-16 rounded-md bg-ground px-2 text-right font-mono text-[12px] text-slate-100 ring-1 ring-white/10";

  return (
    <div className="flex flex-col gap-1.5 rounded-lg bg-white/[0.03] px-2.5 py-2 ring-1 ring-accent/30" data-testid="drive-there">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <p className="min-w-0 grow text-[13px] font-semibold text-slate-50">Click the floor: it drives there.</p>
        {legs.length > 0 && out && (
          <div className="flex flex-wrap gap-1.5">
            <button onClick={undo} data-testid="path-undo" className={small}><Undo2 size={13} aria-hidden />Undo</button>
            <button onClick={clear} data-testid="path-clear" title="Back to the standard program" className={small}><Trash2 size={13} aria-hidden />Clear</button>
            <button data-testid="path-copy" className={small}
              onClick={() => (navigator.clipboard?.writeText(out.code) ?? Promise.reject()).then(() => setCopied(true), () => say("Copying did not work: download it instead."))}>
              <Copy size={13} aria-hidden /><span aria-live="polite">{copied ? "Copied" : "Copy program"}</span></button>
            <button onClick={() => download(out.file, out.code)} data-testid="path-download" className={small}><Download size={13} aria-hidden />.ino<span className="sr-only"> file: download the program that drives this path</span></button>
          </div>
        )}
      </div>
      <p role="status" className="text-[12px] text-slate-300 empty:hidden" data-testid="path-said">{said}</p>
      <details className="text-[12px] text-slate-300">
        <summary className="hit-44v cursor-pointer text-slate-400 hover:text-slate-100" data-testid="path-typed">Or type the moves{legs.length ? ` (${legs.length} so far)` : ""}</summary>
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
          <span className="flex items-center gap-1.5">
            <input type="number" min={1} max={REACH_MM} value={mm} onChange={(e) => setMm(e.target.value)} aria-label="Millimetres to drive" data-testid="path-mm" className={field}
              onKeyDown={(e) => { if (e.key === "Enter") goBy(); }} />mm
            <button onClick={goBy} data-testid="path-forward" className={small}>Add: forward</button>
          </span>
          <span className="flex flex-wrap items-center gap-1.5">
            <input type="number" min={1} max={180} value={deg} onChange={(e) => setDeg(e.target.value)} aria-label="Degrees to turn" data-testid="path-deg" className={field} />degrees
            <button onClick={() => turnBy(1)} data-testid="path-left" className={small}>Add: turn left</button>
            <button onClick={() => turnBy(-1)} data-testid="path-right" className={small}>Add: turn right</button>
          </span>
        </div>
        {legs.length > 0 && <ol aria-label="The moves of your path" data-testid="path-moves" className="mt-2 max-h-20 list-decimal overflow-y-auto pl-5">
          {legs.map((l, i) => <li key={i}>{words(l)}</li>)}</ol>}
      </details>
    </div>
  );
}
