"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { say, type SayAttempt, type SayNote, type SayResult, type SayRow } from "@/lib/say";
import type { SysBuild, SysSaved } from "@/lib/systems";

export type Now = { by: "code" | "model" | null; ahead: number; n: number; of: number; stage: "reading" | "writing" | "building"; rows: SayRow[] };
export type Last = { text: string; build: SysBuild } & ({ kind: "stopped" | "error" | "undone"; message: string; result?: undefined } | { kind: SayResult["kind"]; message?: undefined; result: SayResult });

/** What the workspace does for a sentence: one thing at a time, and the model on screen is its own. */
export interface SayHost {
  build: SysBuild | null; past: SysBuild[]; saved: SysSaved | null; locked: boolean;
  /** Runs when nothing else does. */
  exclusive: (label: string, op: () => Promise<void>) => Promise<void>;
  newOp: () => string;
  /** The changed machine goes on screen, the last one onto the undo steps. */
  take: (next: SysBuild, system?: SysSaved) => void;
  /** A write to the saved system whose answer was lost or refused. True: it was one, and the workspace has said what became of it. */
  lost: (error: unknown, op: string) => Promise<boolean>;
  undo: (steps: number) => void;
}

/** Changing the machine by saying it: the run, what came of the last one, and what is known of each change. */
export function useSay(host: SayHost) {
  const [now, setNow] = useState<Now | null>(null);
  const [text, setText] = useState("");                       // the sentence being worked on
  const [attempts, setAttempts] = useState<SayAttempt[]>([]);
  const [last, setLast] = useState<Last | null>(null);
  const notes = useRef(new WeakMap<SysBuild, SayNote>());     // by the machine a change made, so undo needs no second list
  const abort = useRef<AbortController | null>(null);
  const h = useRef(host);
  h.current = host;
  useEffect(() => () => abort.current?.abort(), []);

  const note = useCallback((build: SysBuild, n: SayNote | undefined) => { if (n) notes.current.set(build, n); }, []);
  const stop = useCallback(() => abort.current?.abort(), []);

  /** A step back of a saved system is built again by the server: the same machine, another object. */
  const moved = useCallback((from: SysBuild, to: SysBuild) => {
    note(to, notes.current.get(from));
    setLast((l) => (l?.build === from ? { ...l, build: to } : l));
  }, [note]);

  const undo = useCallback((steps = 1) => {
    const { past, build } = h.current;
    if (!build || steps > past.length) return;
    const back = steps === 1 ? notes.current.get(build)?.text : notes.current.get(past[past.length - steps + 1])?.text;
    setLast({ kind: "undone", text: "", build: past[past.length - steps],
      message: back ? `Undone. The machine is as it was before “${back}”.` : `Undone. ${steps === 1 ? "The last change is" : `The last ${steps} changes are`} taken back.` });
    h.current.undo(steps);
  }, []);

  /** True when the sentence is done with and the box can be emptied. */
  const run = useCallback(async (sentence: string): Promise<boolean> => {
    const { build, saved, locked, exclusive } = h.current;
    if (!build || locked || abort.current) return false;
    const stopper = abort.current = new AbortController();
    const op = h.current.newOp();
    let done = false, building = false, back = false;
    setText(sentence); setAttempts([]); setLast(null); setNow({ by: null, ahead: 0, n: 1, of: 1, stage: "reading", rows: [] });
    await exclusive("Changing the machine", async () => {
      try {
        const r = await say(build, sentence, saved, op, (e) => {
          if (e.type === "read") setNow((s) => s && { ...s, by: e.by, stage: e.by === "model" ? "writing" : "reading" });
          else if (e.type === "queued") setNow((s) => s && { ...s, ahead: e.ahead });
          else if (e.type === "working") { building = e.stage === "building"; setNow((s) => s && { ...s, ahead: 0, n: e.n, of: e.of, stage: e.stage, rows: e.rows ?? [] }); }
          else if (e.type === "attempt") setAttempts((a) => [...a, e]);
        }, stopper.signal);
        if (r.kind === "undo") {
          done = true;
          if (h.current.past.length) back = true;      // once this turn is over
          else setLast({ kind: "undone", text: sentence, build, message: "There is nothing to undo: this is the machine as it was opened." });
          return;
        }
        if (r.kind === "changed" && r.build) {
          notes.current.set(r.build, { text: sentence, by: r.by, model: r.model, rows: r.rows, failing: r.failing, unmet: r.unmet, note: r.note });
          h.current.take(r.build, r.system);
          done = true;
        }
        setLast({ kind: r.kind, text: sentence, build: r.build ?? build, result: r });
      } catch (e) {
        const stopped = stopper.signal.aborted;
        if (saved && (building || !stopped) && await h.current.lost(e, op)) return;
        setLast(stopped ? { kind: "stopped", text: sentence, build, message: "Stopped. Nothing was changed." }
          : { kind: "error", text: sentence, build, message: e instanceof Error ? e.message : String(e) });
      }
    });
    abort.current = null;
    setNow(null);
    if (back) undo(1);
    return done;
  }, [undo]);

  // a machine that is not the one the last sentence was about: nothing is said of it here
  const about = last && last.build === host.build ? last : null;
  const noteOf = useCallback((b: SysBuild) => notes.current.get(b), []);
  return { now, text, attempts, last: about, run, stop, undo, note, noteOf, moved, clear: () => setLast(null) };
}
export type Say = ReturnType<typeof useSay>;
