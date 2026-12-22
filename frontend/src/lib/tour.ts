// The front page's one-minute tour (components/tour/): whether it is on, and what it asks the server ahead of time.
// The tour presses the page's own buttons and types into its own boxes, so what is on screen is the real page's real answer.
// Each answer the next step needs is asked for while the present step is read; the server keeps it, and the step is quick.
import tour from "@/data/tour.json";
import { driveOf } from "./drive";
import { guideOf } from "./guide";
import { say } from "./say";
import { systems, type SysBuild, type SysSpec } from "./systems";

export const TOUR = tour;
export const TOUR_HREF = `/systems?made=${tour.made}&tour=1`;
/** The recorded design that passes its checks standing still and hits its own screw when run. */
export const SCREW_HREF = `/systems?run=${tour.screw}&tour=1`;
export const screwRecording = () => import("@/components/systems/recorded/dev_arm_90.json").then((m) => m.default as unknown as { request: string; spec: SysSpec });

const listeners = new Set<() => void>();
let on = false;
const put = (v: boolean) => { on = v; listeners.forEach((l) => l()); };
export const tourStore = {
  subscribe: (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; },
  on: () => on,
};

/** What is being worked out ahead. Each settles when the server has the answer, or could not give one: never an error. */
export interface Ahead { screw: Promise<unknown>; wheels: Promise<unknown>; deck: Promise<unknown>; guide: Promise<unknown>; drive: Promise<unknown> }
let ahead: Ahead | null = null;

/** The same requests the page will send, sent early and their answers dropped here. */
export function prepare(): Ahead {
  if (ahead) return ahead;
  const stop = new AbortController();
  const ask = async (build: SysBuild, text: string) => (await say(build, text, null, "", () => undefined, stop.signal)).build!;
  const wheels = systems.made(tour.made).then((m) => ask(m.build, tour.wheels));
  const screw = screwRecording().then(async (r) => {
    const b = await systems.build(r.spec);
    await systems.motion(b.spec);
    await systems.motionFix(b.spec, r.request);
  });
  const quiet = (p: Promise<unknown>) => p.then(() => undefined, () => { ahead = null; });
  return (ahead = {
    screw: quiet(screw),
    wheels: quiet(wheels),
    deck: quiet(wheels.then((b) => ask(b, tour.deck))),
    guide: quiet(wheels.then((b) => guideOf(b.spec))),
    drive: quiet(wheels.then((b) => Promise.all([driveOf(b.spec), systems.motion(b.spec)]))),
  });
}

/** Pointing at the button fetches the machine, so that it opens at once. */
export const near = () => { systems.made(tour.made).catch(() => undefined); };
export function startTour() {
  if (on) return;
  prepare();
  put(true);
}
export const endTour = () => { ahead = null; put(false); };
