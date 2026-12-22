// The nine steps of the one-minute tour. Each does what a visitor would do on the real page: presses the page's buttons,
// types into its boxes, and waits for the real answer. Nothing here holds an answer; captions state no number of their own.
import { systems } from "@/lib/systems";
import { SCREW_HREF, screwRecording, TOUR, TOUR_HREF, type Ahead } from "@/lib/tour";

/** Thrown into a step that was left (Next, Back, Leave) before it was done. */
export class Left extends Error {}

export interface Hands {
  ahead: Ahead;
  /** Throws Left once this step has been left. */
  live: () => void;
  /** Opens a page and returns once the tour has seen it open (throws Left once this step has been left). */
  go: (href: "/" | typeof TOUR_HREF | typeof SCREW_HREF) => Promise<void>;
}

/** A still picture a step lays over the view, made once from FORGE's solids, with what it shows in words. */
export interface Picture { src: string; title: string; note: string }

export interface Step {
  id: "sentence" | "run" | "screw" | "fixed" | "change" | "refuse" | "drive" | "guide" | "you";
  /** What it talks about: outlined while the step is on. */
  at: string;
  /** Puts the page in the state the step is about, and returns the caption to read with it. */
  run: (h: Hands) => Promise<string | { words: string; picture: Picture }>;
}

const el = <T extends HTMLElement = HTMLElement>(id: string) => document.querySelector<T>(`[data-testid="${id}"]`);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Waits until `what` finds something. A page that is slow is waited for; the visitor can always press Next or Leave. */
async function until<T>(h: Hands, what: () => T | null | undefined | false, ms = 120_000): Promise<T> {
  const t0 = Date.now();
  for (;;) {
    h.live();
    const got = what();
    if (got) return got;
    if (Date.now() - t0 > ms) throw new Error("the page did not answer");
    await sleep(60);
  }
}

/** Waits for something that is asked of the server (or fetched) for at most `ms`: past that the step has failed, it is never waited on. */
async function within<T>(h: Hands, what: Promise<T>, ms = 120_000): Promise<T> {
  let cut = 0;
  try {
    const got = await Promise.race([what, new Promise<never>((_, no) => { cut = window.setTimeout(() => no(new Error("the server did not answer")), ms); })]);
    h.live();
    return got;
  } finally { clearTimeout(cut); }
}

const press = (id: string) => el<HTMLButtonElement>(id)?.click();
const enabled = (id: string) => { const b = el<HTMLButtonElement>(id); return b && !b.disabled ? b : null; };
/** A value typed or chosen as the page's own code sees a visitor do it (React reads the element's own setter). */
function set(node: HTMLInputElement | HTMLSelectElement, value: string, event: "input" | "change") {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value")!.set!.call(node, value);
  node.dispatchEvent(new Event(event, { bubbles: true }));
}

const changes = () => Number(/(\d+) change/.exec(el("sys-unsaved")?.textContent ?? "")?.[1] ?? 0);
const idle = (h: Hands) => until(h, () => !el("sys-busy") && !el("say-now"));

/** The machine page showing the design that was asked for in these words: opened if something else is there. */
async function open(h: Hands, request: string, href: typeof TOUR_HREF | typeof SCREW_HREF) {
  const mine = () => (el("sys-proposal")?.textContent?.includes(request.slice(0, 40)) ? true : null);
  if (window.location.pathname.replace(/\/$/, "") === "/systems") {
    if (el("guide")) { press("guide-close"); await until(h, () => !el("guide") && el("systems")); }
    if (el("sys-tab-part")) press("sys-tab-part");
    press("sys-whole");
    await sleep(30);
    if (mine()) return;
    await changed(h, 0);
    await h.go("/");       // something else is open: the step's machine is opened afresh
    await until(h, () => el("home"));
  }
  await h.go(href);
  await until(h, mine);
}

/** The tour's machine, on the machine page, as it was designed or as the tour has changed it. */
async function machine(h: Hands) {
  const { request } = await within(h, systems.made(TOUR.made));
  await open(h, request, TOUR_HREF);
}

/** The arm that hits its own screw, run until FORGE has said so and looked for a fix. */
async function stopped(h: Hands) {
  const { request } = await within(h, screwRecording());
  await open(h, request, SCREW_HREF);
  await changed(h, 0);
  el("sys-panel")?.scrollTo({ top: 0 });
  // the page runs it as it opens; after Back it is pressed here
  await until(h, () => enabled("sys-run"));
  await sleep(300);
  if (!el("sys-run-strip")) press("sys-run");
  await until(h, () => ["done", "error"].includes(el("sys-fix")?.dataset.state ?? "") || el("sys-run-check")?.dataset.status === "clear", 240_000);
}

async function sayIt(h: Hands, text: string, prepared: Promise<unknown>) {
  await within(h, prepared);
  await idle(h);
  const box = await until(h, () => el<HTMLInputElement>("say-text"));
  set(box, text, "input");
  await until(h, () => enabled("say-go"));
  box.form!.requestSubmit();
  await until(h, () => el("say-card")?.textContent?.includes(text) && !el("say-now"));
  return el("say-head")?.textContent ?? "";
}

/** The changes the tour makes, in the order it makes them: undone or made until there are `n`. */
async function changed(h: Hands, n: number) {
  await idle(h);
  while (changes() > n) {
    const was = changes();
    (await until(h, () => enabled("sys-undo"))).click();
    await until(h, () => changes() < was);
  }
  if (n >= 1 && changes() < 1) await sayIt(h, TOUR.wheels, h.ahead.wheels);
}

const stopRun = () => { if (el("sys-run")?.textContent === "Pause") press("sys-run"); };
/** The panel's box scrolls so that the step's subject is at its top. */
const bring = (selector: string) => document.querySelector(selector)?.scrollIntoView({ block: "start", behavior: "auto" });
const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export const STEPS: Step[] = [
  { id: "sentence", at: '[data-testid="sys-asked"]', run: async (h) => {
    await machine(h); await changed(h, 0); stopRun(); press("sys-run-reset");
    await until(h, () => el("sys-asked")?.querySelector("table"));
    bring('[data-testid="sys-proposal"]');      // the sentence is at its top, what was measured under it
    return "One sentence in: FORGE’s own AI designed this, earlier. Asked, beside measured.";
  } },
  { id: "run", at: '[data-testid="sys-run-strip"]', run: async (h) => {
    await machine(h); await changed(h, 0);
    el("sys-panel")?.scrollTo({ top: 0 });
    if (el("sys-run")?.textContent !== "Pause") (await until(h, () => enabled("sys-run"))).click();
    const got = await until(h, () => { const s = el("sys-run-check")?.dataset.status; return s && s !== "waiting" ? s : null; });
    // a device that asks for less motion gets the answer and a standing machine
    if (still()) { await until(h, () => el("sys-run")?.textContent === "Pause"); press("sys-run"); }
    if (got !== "clear") return "Run it: FORGE turns the real parts and says what it found.";
    return still() ? "FORGE turned the real parts and found none that hits another. Run it to watch."
      : "Run it. The real parts turn, and none hits another.";
  } },
  { id: "screw", at: '[data-testid="sys-fix"]', run: async (h) => {
    await stopped(h);
    el("sys-fix")?.scrollIntoView({ block: "nearest", behavior: "auto" });
    return el("sys-fix-0") ? "An AI’s design passed every check standing still. Run, it hits its own screw. FORGE offers a fix."
      : "Another design, run: FORGE says what it found.";
  } },
  { id: "fixed", at: '[data-testid="sys-run-strip"]', run: async (h) => {
    const { request } = await within(h, screwRecording());
    if (!(changes() > 0 && el("sys-proposal")?.textContent?.includes(request.slice(0, 40)))) {
      await stopped(h);
      const fix = el<HTMLButtonElement>("sys-fix-0");
      if (!fix) return "FORGE offered no fix here.";
      fix.click();
      await until(h, () => changes() > 0);
    }
    await idle(h);
    const got = await until(h, () => { const s = el("sys-run-check")?.dataset.status; return s && s !== "waiting" && s !== "collision" ? s : null; }, 180_000);
    el("sys-panel")?.scrollTo({ top: 0 });
    return got === "clear" ? "One click, and it turns all the way round. Tested by ordinary code, not AI." : "FORGE made the change and ran it again.";
  } },
  { id: "change", at: '[data-testid="say-card"]', run: async (h) => {
    await machine(h); await changed(h, 0);
    const head = await sayIt(h, TOUR.wheels, h.ahead.wheels);
    bring('[data-testid="say-card"]');
    return head.startsWith("Changed") ? "Change it by saying it. Both wheels grow, and the skids follow."
      : "Change it by saying it. The card says what FORGE did.";
  } },
  { id: "refuse", at: '[data-testid="say-card"]', run: async (h) => {
    await machine(h); await changed(h, 1);
    const head = await sayIt(h, TOUR.deck, h.ahead.deck);
    bring('[data-testid="say-card"]');
    if (!head.startsWith("FORGE refused")) return "Ask for a 40 mm deck. The card says what FORGE did.";
    return { words: "Ask for a 40 mm deck and FORGE refuses: the two motors would overlap.",
      picture: { src: "/tour/overlap.webp", title: "The two motors would overlap.", note: "Refused, so not built. Red is the space both motors would take." } };
  } },
  { id: "drive", at: '[data-testid="drive-dialog"]', run: async (h) => {
    if (!el("drive-dialog")) {
      await machine(h); await changed(h, 1);
      press("sys-focus-clear");
      const was = document.activeElement as HTMLElement | null;
      (await until(h, () => enabled("sys-drive"))).click();
      const box = await until(h, () => el<HTMLDialogElement>("drive-dialog"));
      // the page opens it as a modal box, which would shut the tour's own buttons out: it is opened again beside them
      if (box.matches(":modal")) { box.close(); box.show(); was?.focus({ preventScroll: true }); }
    }
    // the program, and what FORGE found stepping the parts through the motion: both asked for ahead
    await until(h, () => el("drive-none") ?? (el("drive-code") && el("drive-motion")?.dataset.state !== "checking"), 180_000);
    return el("drive-none") ? "Drive it: FORGE says why there is no program for this one."
      : "Drive it: an Arduino program for its motors, with wiring. Ordinary code wrote it.";
  } },
  { id: "guide", at: '[data-testid="guide-sheet"]', run: async (h) => {
    if (!el("guide")) {
      await machine(h); await changed(h, 1);
      (await until(h, () => enabled("sys-guide"))).click();
    }
    // the list of steps is there once the server has worked them out; a new machine's takes a while on a server not warmed
    const jump = await until(h, () => el<HTMLSelectElement>("guide-jump") ?? (el("guide-none") ? "none" : null), 180_000);
    if (jump === "none") return "Build it: FORGE says what it could not work out here.";
    const wheel = Array.from(jump.options).find((o) => /left wheel/i.test(o.text));
    if (wheel) set(jump, wheel.value, "change");
    return "Build it: each step in 3D, with its screws and hex key.";
  } },
  { id: "you", at: '[data-testid="home-ask"], [data-testid="home-try"]', run: async (h) => {
    if (el("guide")) {
      const jump = el<HTMLSelectElement>("guide-jump");
      if (jump) set(jump, "0", "change");      // the visitor's own look at the guide starts at its start
      await sleep(50);
      press("guide-close"); await until(h, () => el("systems"));
    }
    if (el("systems")) await changed(h, 0);      // what the tour changed is not left behind as the visitor's
    if (!el("home")) await h.go("/");
    // until the page knows whether FORGE's model is there, its links wait unseen; the box takes their place when it is
    const box = await until(h, () => el<HTMLTextAreaElement>("own-request") ?? document.querySelector<HTMLElement>('[data-testid="home-try"]:not(.invisible) a'));
    box.scrollIntoView({ block: "center" });
    box.focus({ preventScroll: true });
    return box.tagName === "TEXTAREA" ? "Now you: describe a machine." : "Now you: open a machine and change it.";
  } },
];
