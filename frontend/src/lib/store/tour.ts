// The guided demo's controls (Next, Back, Pause, Skip to the end, Stop), shared by both tours, and the short tour.
// Every step is a real request to the server: nothing is stored or pre-recorded. A step shown again after Back says
// that it is shown again and when it was first shown; it is not computed again and not passed off as new.
import { api, baseHeaders } from "../api";
import type { ForgeState } from "./index";
import { wait } from "./util";
import { refusedOutcome, systemsOutcome } from "../tourWords";

type Set = (p: Partial<ForgeState>) => void;
type Get = () => ForgeState;
type Tour = NonNullable<ForgeState["tour"]>;

/** What the buttons ask of the running demo, and the jobs it started that are stopped when it is left. */
export const ctl = {
  restore: null as (() => void) | null,
  run: 0, next: false, back: false, skip: false,
  /** the demo asked the strength question now being solved */
  ask: false,
  /** the demo started the generative run now going */
  gen: false,
  fetch: null as AbortController | null,
  /** the STEP file the export step fetched and checked: saved only when the visitor presses Download */
  file: null as null | { blob: Blob; name: string },
};

/** A new run of the demo: `on()` is true while it is this run and it has not been stopped. */
export function begin(get: Get): () => boolean {
  ctl.restore?.();
  const mine = ++ctl.run;
  Object.assign(ctl, { next: false, back: false, skip: false, ask: false, gen: false, fetch: null, file: null });
  return () => mine === ctl.run && !!get().tour;
}

/** Stops what the demo started and is still running: the export's download, the strength question, the generative run. */
export function stopJobs(get: Get) {
  ctl.fetch?.abort();
  ctl.fetch = null;
  if (ctl.ask) { ctl.ask = false; get().cancelAsk(); }
  if (ctl.gen) { ctl.gen = false; if (get().gen.running) get().cancelGenerative(); }
}

/** The demo is left: its loop ends, and so do its jobs. */
export function release(get: Get) {
  ctl.restore?.();
  ctl.run++;
  stopJobs(get);
  ctl.file = null;
}

export type Held = "time" | "next" | "back" | "skip" | "stop";
/** Waits `ms` of unpaused time, or until a button says otherwise. Next stays pressed for the rest of the step. */
export async function hold(get: Get, on: () => boolean, ms: number): Promise<Held> {
  let left = ms, last = Date.now();
  for (;;) {
    if (!on()) return "stop";
    if (ctl.skip) return "skip";
    if (ctl.next) return "next";
    if (ctl.back) { ctl.back = false; return "back"; }
    const now = Date.now();
    if (!get().tour?.paused) left -= now - last;
    last = now;
    if (left <= 0) return "time";
    await wait(Math.min(100, Math.max(10, left)));
  }
}

/** Runs one step, but does not wait for it once Skip to the end is pressed or the demo is stopped. */
export async function orSkip<T>(on: () => boolean, step: Promise<T>): Promise<T | undefined> {
  let over = false;
  const left = (async () => { while (!over && on() && !ctl.skip) await wait(100); return undefined; })();
  return Promise.race([step.finally(() => { over = true; }), left]);
}

/** Saves the STEP file the export step fetched. */
export function saveTourFile() {
  const f = ctl.file;
  if (!f) return;
  const url = URL.createObjectURL(f.blob);
  const a = document.createElement("a");
  a.href = url; a.download = f.name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

const REQUEST = "Make a phone stand for my desk.";
const EDIT = "Make it 100 mm wide for a tablet.";
const WHEEL = "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.";
const QUESTION = "Will it hold 5 kg on the shelf?";
/** How many steps the short tour has (the start screen says so). */
export const SHORT_STEPS = 6;

type Shown = { caption: string; credit?: string; download?: string };
interface Step {
  title: string;
  /** null: the demo was stopped or skipped on while it ran */
  run: () => Promise<Shown | null>;
  /** puts the step's result back on screen, for Back; without it the step is never gone back to */
  view?: () => Promise<void>;
  /** when the demo moves off the step */
  leave?: () => void;
}

const secs = (t0: number) => { const s = (Date.now() - t0) / 1000; return `${s < 10 ? s.toFixed(1) : s.toFixed(0)} s`; };
const clock = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const n1 = (v: number) => String(+v.toFixed(1));

/** The short tour: six steps, each a real request, in the order that shows the most soonest. */
export async function runShortTour(set: Set, get: Get) {
  const on = begin(get);
  const ok = () => on() && !ctl.skip;
  const put = (p: Partial<Tour>) => { const t = get().tour; if (t && on()) set({ tour: { ...t, ...p } }); };
  const pause = (ms: number) => hold(get, on, ms);
  const mem: { stand: string | null; wheel: string | null; bracket: string | null } = { stand: null, wheel: null, bracket: null };

  /** A request that cannot be interrupted: the caption's second line says what the server is computing, and since when. */
  const sent = async <T>(what: string, p: Promise<T>): Promise<T> => {
    put({ waiting: { what, since: Date.now() } });
    try { return await p; } finally { put({ waiting: null }); }
  };
  /** Waits for something the page will show; Next stops the waiting. */
  const until = async (cond: () => boolean, what: string, limit: number): Promise<"yes" | "next" | "limit" | "off"> => {
    put({ waiting: { what, since: Date.now() } });
    const end = Date.now() + limit;
    try {
      for (;;) {
        if (!ok()) return "off";
        if (cond()) return "yes";
        if (ctl.next) return "next";
        if (Date.now() > end) return "limit";
        await wait(100);
      }
    } finally { put({ waiting: null }); }
  };
  /** The request before this one has been answered (a request sent while another is out would be dropped). */
  const idle = async (): Promise<boolean> => {
    if (!get().busy) return true;
    put({ waiting: { what: "the request before this one, which the server is still answering", since: Date.now() } });
    const end = Date.now() + 120_000;
    while (ok() && get().busy && Date.now() < end) await wait(100);
    put({ waiting: null });
    return !get().busy;
  };
  const failed = (name: string, why?: string) =>
    `${name}: this step did not finish. ${why ?? (get().error ? "The reason is shown on the page." : "The server gave no result.")} The demo goes on.`;
  const BUSY = "The server was still answering the request before it.";
  const toParts = async (): Promise<boolean> => {
    if (get().page === "parts") return true;
    get().navigate?.("/parts");
    const end = Date.now() + 30_000;
    while (on() && get().page !== "parts" && Date.now() < end) await wait(100);
    return get().page === "parts";
  };
  const open = async (id: string | null, tab: ForgeState["rightTab"]) => {
    if (id && get().project?.id !== id && !get().busy) await get().openProject(id);
    if (on()) set({ rightTab: tab });
  };
  const reply = () => {
    const m = (get().project?.messages ?? []).filter((x) => x.role === "assistant");
    return m.length ? m[m.length - 1].content.trim() : "";
  };

  let original: Pick<ForgeState, "project" | "build"> | null = null;
  const steps: Step[] = [
    { title: `A plain typed request: “${REQUEST}” FORGE turns it into a spec and the CAD kernel builds a real solid…`,
      view: async () => {
        await open(mem.stand, "assistant");
        if (!ok() || !original || get().project?.id !== mem.stand) return;
        // Both steps share a project. Preview the first result locally until Next, Skip or Stop.
        const { project, build } = get();
        const preview = original;
        ctl.restore = () => {
          ctl.restore = null;
          if (get().build === preview.build && get().project === preview.project) set({ project, build });
        };
        set(preview);
      },
      leave: () => ctl.restore?.(),
      run: async () => {
        await get().newDesign();
        if (!(await idle())) return ok() ? { caption: failed("A typed request", BUSY) } : null;
        const t0 = Date.now();
        await sent("the sentence is read into a parametric spec, and the CAD kernel builds and measures the solid", get().sendMessage(REQUEST));
        if (!ok()) return null;
        const b = get().build, p = get().project;
        if (!b || !p || get().error) return { caption: failed("A typed request") };
        mem.stand = p.id;
        original = { project: p, build: b };
        const t = b.analysis.totals;
        return { credit: "a phone stand built from one typed sentence",
                 caption: `One typed sentence became a real solid in ${secs(t0)}: a phone stand, ${t.bbox_size.map(n1).join(" × ")} mm, ` +
                          `${t.mass_g.toFixed(0)} g in ${b.analysis.material.name}, measured on the geometry.` };
      } },
    { title: `A change by words: “${EDIT}” Only what was asked for changes, and the part is rebuilt…`,
      view: () => open(mem.stand, "assistant"),
      run: async () => {
        const p = get().project;
        if (!mem.stand || p?.id !== mem.stand || !get().build)
          return { caption: "A change by words: skipped, because the phone stand of step 1 is not on screen. The demo goes on." };
        if (!(await idle())) return ok() ? { caption: failed("A change by words", BUSY) } : null;
        const before = p.versions.length, t0 = Date.now();
        await sent("the change is read, the spec edited and the solid rebuilt and measured", get().sendMessage(EDIT));
        if (!ok()) return null;
        const now = get().project;
        if (get().error || !now || now.id !== mem.stand || now.versions.length <= before) return { caption: failed("A change by words") };
        return { credit: "a change made by words",
                 caption: `Changed by words. FORGE answered: ${reply()} Rebuilt and measured again in ${secs(t0)}, as version ` +
                          `${now.versions.length}; the one before is kept.` };
      } },
    { title: "Engineering checks: a robot wheel is built from a sentence and every check is measured on it…",
      view: () => open(mem.wheel, "analysis"),
      run: async () => {
        await get().newDesign();
        if (!(await idle())) return ok() ? { caption: failed("Engineering checks", BUSY) } : null;
        await sent("the CAD kernel builds a wheel and measures it for the checks", get().sendMessage(WHEEL));
        if (!ok()) return null;
        const b = get().build, p = get().project;
        if (!b || !p || get().error) return { caption: failed("Engineering checks") };
        mem.wheel = p.id;
        set({ rightTab: "analysis" });
        const bad = b.analysis.checks.filter((c) => c.status === "warn" || c.status === "fail");
        if (!bad.length)
          return { caption: `Engineering checks: the wheel was built and all ${b.analysis.checks.length} checks pass, so there was nothing to fix this time.` };
        put({ caption: `The checks caught a real problem on this wheel: “${bad[0].title}” ${bad[0].status === "fail" ? "fails" : "has a warning"}` +
                       `${bad.length > 1 ? `, and so ${bad.length === 2 ? "does one more check" : `do ${bad.length - 1} more`}` : ""}. FORGE now tries a fix and measures the rebuilt part again…` });
        if ((await pause(2500)) === "stop" || !ok()) return null;
        await sent("a fix is applied, the wheel rebuilt, and every check measured again", get().fixChecks());
        if (!ok()) return null;
        const f = get().lastFix;
        if (get().error || !f || f.projectId !== mem.wheel) return { caption: failed("The fix") };
        const o = f.outcome;
        if (!o.applied) return { caption: "The checks caught a real problem, but no fix was kept, so the part is unchanged. The card lists what was tried." };
        const c = o.changes[0];
        const what = c ? `${c.label} ${c.from ?? ""} → ${c.to}${o.changes.length > 1 ? ` and ${o.changes.length - 1} more` : ""}` : "one dimension";
        const fixed = o.table.filter((r) => r.outcome === "fixed").map((r) => r.title);
        const n = (k: { warn: number; fail: number }) => k.warn + k.fail;
        return { credit: bad[0].id === "wall_raycast" || bad[0].id === "min_radius" || bad[0].id === "orientation"
                   ? "a check that caught a printing problem and the fix for it" : "a check that caught a problem and the fix for it",
                 caption: `The fix: ${what}. The wheel was rebuilt and measured again:` +
                          `${fixed.length ? ` “${fixed[0]}” now passes.` : ""} Checks with a warning or failure: ${n(o.counts.before)} before, ${n(o.counts.after)} after.` };
      } },
    { title: "A whole machine: the two-wheel robot base, its parts linked by rules. The demo asks for a deck only 40 mm wide, which cannot work…",
      leave: () => set({ tourSystem: null }),
      run: async () => {
        const go = get().navigate;
        if (!go) return { caption: failed("A whole machine", "The page could not be changed.") };
        set({ tourSystem: { phase: "asked", part: "deck", param: "width", value: 40 } });
        go("/systems?example=robot_chassis");
        const w = await until(() => get().tourSystem?.phase === "done",
          "the robot base is built and checked; then the narrower deck is tried on the whole machine and every check run again", 240_000);
        if (w === "off") { if (on()) set({ tourSystem: null }); return null; }
        let t = get().tourSystem;
        if (!t) return null;
        if (t.phase !== "done") {
          t = { ...t, phase: "done", ok: false,
                unfinished: w === "next" ? "Next was pressed before the machine page answered." : "No answer came from the machine page within 4 minutes." };
          set({ tourSystem: t });
        }
        if (t.unfinished || t.ok) return { caption: systemsOutcome(t) };
        return { credit: "a robot base that refused a change its checks fail", caption: refusedOutcome(t) };
      } },
    { title: `A strength check: a shelf bracket is opened and asked “${QUESTION}” A first estimate comes from a coarse mesh while the fine check runs…`,
      view: () => open(mem.bracket, "simulate"),
      run: async () => {
        if (!(await idle())) return ok() ? { caption: failed("A strength check", BUSY) } : null;
        const opened = await sent("the CAD kernel builds a shelf bracket", get().startFromTemplate("bracket"));
        if (!ok()) return null;
        // the question goes only to the bracket this step opened, while it is the design on screen
        if (!opened || get().project?.id !== opened || !get().build)
          return { caption: failed("A strength check", get().error ? "The bracket could not be opened; the reason is shown on the page." : "The bracket is no longer open.") };
        mem.bracket = opened;
        ctl.ask = true;
        void get().sendMessage(QUESTION);
        const mine = () => { const a = get().sim.ask; return a && a.projectId === opened ? a : null; };
        const w = await until(() => !!mine()?.estimate || (mine()?.answer ?? null) !== null || !!get().error,
          "a finite-element solve on a coarse mesh, for the first estimate; the fine mesh is being solved as well", 180_000);
        if (w === "off") return null;
        const a = mine();
        if (a && a.answer !== null && a.ok)
          return { credit: "a finite-element strength check of a bracket", caption: `“${QUESTION}” ${a.fallback ? "The fine check did not finish, so the normal mesh answered" : "The fine mesh answered"}: ${a.answer.split(". ")[0]}.` };
        if (a && a.answer !== null)   // neither mesh finished: nothing is still running, and an estimate is no result
          return { caption: failed("A strength check", `${a.answer.split(". ")[0].replace(/\.$/, "")}.`) };
        if (a?.estimate)
          return { credit: "a first strength estimate of a bracket",
                   caption: `“${QUESTION}” First estimate, on a coarse mesh (${a.estimate.dofs.toLocaleString()} unknowns, solved in ` +
                            `${a.estimate.seconds.toFixed(0)} s): ${a.estimate.text}, safety factor ${a.estimate.sf.toFixed(2)}. ` +
                            "An estimate, not the result: the fine check is still running." };
        if (w === "next") return { caption: "A strength check: Next was pressed before the first estimate came. The check is still running; its answer will be in the Strength tab." };
        return { caption: failed("A strength check", get().error ? undefined : "No estimate came within 3 minutes.") };
      } },
    { title: "Export: the part on screen is written as a STEP file, which the kernel then reads back to check it…",
      view: async () => undefined,
      run: async () => {
        const p = get().project, head = p?.head_version_id;
        if (!p || !head || !get().build) return { caption: "Export: skipped, because no part is on screen. The demo goes on." };
        const ac = ctl.fetch = new AbortController();
        put({ waiting: { what: "the kernel writes the STEP file, reads it back and compares the volume", since: Date.now() } });
        try {
          const res = await fetch(api.exportUrl(p.id, head, "step"), { headers: baseHeaders(), signal: ac.signal });
          if (!res.ok) {
            const b = await res.json().catch(() => ({})) as { error?: string };
            throw new Error(b.error || `the server answered ${res.status}`);
          }
          const head1 = res.headers.get("X-Forge-Verification");
          const v = head1 ? JSON.parse(head1) as { ok: boolean; bytes: number; reimported_solids?: number; volume_error_pct?: number } : null;
          const blob = await res.blob();
          if (!ok()) return null;
          const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || "forge.step";
          ctl.file = { blob, name };
          const kb = `${(blob.size / 1024).toFixed(0)} KB`;
          const tail = " Nothing is saved to your computer unless you press Download STEP.";
          if (!v) return { download: name, caption: `Export: ${p.name} written as a STEP file (${kb}). The server sent no read-back report with it.${tail}` };
          if (!v.ok) return { download: name, caption: `Export: ${p.name} written as a STEP file (${kb}), but its read-back check failed.${tail}` };
          return { download: name, credit: "a STEP file read back and checked",
                   caption: `Export: ${p.name} written as a STEP file (${kb}) and read back by the kernel: ${v.reimported_solids ?? "?"} ` +
                            `solid${v.reimported_solids === 1 ? "" : "s"}, volume differs by ${v.volume_error_pct?.toExponential(1) ?? "?"} %.${tail}` };
        } catch (e) {
          if (!ok()) return null;
          return { caption: failed("Export", `The file could not be fetched: ${e instanceof Error ? e.message : String(e)}.`) };
        } finally {
          if (ctl.fetch === ac) ctl.fetch = null;
          put({ waiting: null });
        }
      } },
  ];

  const total = steps.length;
  const done: (Shown & { at: string } | undefined)[] = [];
  set({ tour: { kind: "short", step: 1, total, caption: steps[0].title } });
  let i = 0, skipped = false;
  while (i < total) {
    if (!on()) return;
    if (ctl.skip) { skipped = true; break; }
    ctl.next = false; ctl.back = false;
    const st = steps[i], was = done[i];
    let caption: string;
    if (was) {
      // gone back to, or passed again on the way forward: shown as it was, and said to be
      caption = `Shown again, not computed again (first shown at ${was.at}). ${was.caption}`;
      put({ step: i + 1, caption, again: true, waiting: null, nextQueued: false, canBack: false, download: was.download });
      if (st.view) await st.view();
    } else {
      put({ step: i + 1, caption: st.title, again: false, waiting: null, nextQueued: false, canBack: false, download: undefined });
      if (!(await toParts())) { if (on()) get().stopTour(); return; }
      const r = await orSkip(on, st.run());
      if (!on()) return;
      if (ctl.skip) { skipped = true; break; }
      if (!r) return;
      done[i] = { ...r, at: clock() };
      caption = r.caption;
      put({ caption, waiting: null, download: r.download });
    }
    if (!on()) return;
    // Back: only to a step whose result can be put back on screen without computing anything, and not while a request is out
    const canBack = i > 0 && !!done[i - 1] && !!steps[i - 1].view && !!st.view && !get().busy;
    put({ canBack });
    // long enough to read at an ordinary pace (2 s and a quarter of a second a word), whatever the step took; Pause holds it
    const how = await pause(2000 + 250 * caption.split(/\s+/).length);
    if (how === "stop") return;
    if (how === "skip") { skipped = true; break; }
    st.leave?.();
    if (how === "back") { put({ paused: true }); i--; } else i++;
  }
  if (!on()) return;
  if (skipped) { ctl.restore?.(); stopJobs(get); set({ tourSystem: null }); }
  const credits = done.flatMap((d) => (d?.credit ? [d.credit] : []));
  const shown = credits.length > 1 ? `${credits.slice(0, -1).join(", ")} and ${credits[credits.length - 1]}` : credits[0] ?? "nothing that finished";
  set({ tour: { kind: "short", step: total, total, closing: true, download: ctl.file?.name,
                caption: `${skipped ? "The demo was skipped to its end. It showed" : "That was the short demo:"} ${shown}. ` +
                         "Next: type your own request, or run the full tour from the start screen." } });
}
