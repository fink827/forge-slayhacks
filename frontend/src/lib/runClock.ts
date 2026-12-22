// Where a running machine is, and how it gets to the next frame. The view reads it every frame and the controls a few
// times a second; React renders neither for it. What moves, about which line and how fast against what is the server's
// (forge/systems/motion.py): this file only counts the motion's value up and down.
import type { SysRunCheck, SysRunMotion } from "./systems";

/** How fast a machine is shown when its design gives no speed: its fastest shaft, degrees a second. */
const SHOWN = 120;
/** The fastest anything is shown: past this a turning part blurs into steps at 60 frames a second. */
const FASTEST = 540;
/** A swing to and fro between two angles where parts meet. */
const SWING = 45;
const HOLD_S = 1.3;

const fastest = (m: SysRunMotion) => Math.max(...m.groups.map((g) => Math.abs(g.per_unit)), 1e-9);

/** Units of the motion for each second on screen, and how that compares with the machine's own speed (null: it has none). */
export function shownSpeed(m: SysRunMotion): { perSecond: number; slower: number | null } {
  if (m.kind === "swing") return { perSecond: 0, slower: null };
  const most = (m.groups.some((g) => g.mesh) ? SHOWN : FASTEST) / fastest(m);
  if (!m.unit_per_s) return { perSecond: SHOWN / fastest(m), slower: null };
  if (m.unit_per_s <= most) return { perSecond: m.unit_per_s, slower: 1 };
  const slower = Math.ceil(m.unit_per_s / most);
  return { perSecond: m.unit_per_s / slower, slower };
}

const ease = (x: number) => (1 - Math.cos(Math.PI * Math.min(Math.max(x, 0), 1))) / 2;

export class RunClock {
  /** The motion's value: degrees of the part it is counted by, 0 as built. */
  value = 0;
  playing = false;
  /** Set when a collision the check found has been reached: the motion waits there. */
  stopped = false;
  private way: 1 | -1 = 1;
  private leg: { from: number; to: number; seconds: number; t: number; hold: number } | null = null;
  private limits: [number, number] = [-Infinity, Infinity];
  private readonly heard = new Set<() => void>();
  private readonly speed: number;

  constructor(readonly motion: SysRunMotion) { this.speed = shownSpeed(motion).perSecond; }

  subscribe = (cb: () => void) => { this.heard.add(cb); return () => { this.heard.delete(cb); }; };
  private tell() { this.heard.forEach((cb) => cb()); }

  /** What the check found decides how far the machine runs: up to where two parts meet, never through them. */
  learn(check: SysRunCheck | null) {
    const c = check?.clash;
    this.limits = !c ? [-Infinity, Infinity] : check.free ?? (c.at > 0 ? [-Infinity, c.at] : c.at < 0 ? [c.at, Infinity] : [0, 0]);
    if (this.motion.kind === "swing" && c) this.limits = [c.at, Infinity];
    if (this.value < this.limits[0] || this.value > this.limits[1]) { this.value = this.motion.kind === "swing" ? this.motion.open ?? 0 : 0; this.leg = null; }
    this.tell();
  }

  play() {
    if (this.stopped && this.motion.kind !== "swing") this.way = this.value >= this.limits[1] ? -1 : 1;   // back the other way
    this.stopped = false; this.playing = true;
    this.tell();
  }
  pause() { if (!this.playing) return; this.playing = false; this.tell(); }
  /** The scrubber: the fingers go no further than the object, or than where two parts meet. */
  set(value: number) {
    const m = this.motion;
    this.value = m.kind === "swing" ? Math.min(Math.max(value, m.close ?? 0, this.limits[0]), m.open ?? value) : value;
    this.leg = null; this.playing = false; this.stopped = false;
    this.tell();
  }

  /** One frame. */
  tick(dt: number) {
    if (!this.playing) return;
    if (this.motion.kind === "swing") this.swing(dt);
    else {
      const [lo, hi] = this.limits;
      const speed = Number.isFinite(lo) || Number.isFinite(hi) ? Math.min(this.speed, SWING / fastest(this.motion)) : this.speed;
      this.value += this.way * speed * dt;
      if (this.value >= hi || this.value <= lo) {
        this.value = Math.min(Math.max(this.value, lo), hi);
        this.playing = false; this.stopped = true;
      }
    }
    this.tell();
  }

  /** Open, close on the object (or as far as the fingers are built to), hold, and again. */
  private swing(dt: number) {
    const open = this.motion.open ?? 0, shut = Math.max(this.motion.close ?? 0, this.limits[0]);
    if (!this.leg) {
      const closing = this.value >= open - 1e-6;
      const to = closing ? shut : open, share = Math.abs(to - this.value) / Math.max(open - shut, 1e-6);
      this.leg = { from: this.value, to, seconds: Math.max(0.35, (closing ? 1.8 : 1.2) * Math.min(share, 1.5)), t: 0, hold: closing ? HOLD_S : 0.35 };
    }
    const g = this.leg;
    g.t += dt;
    this.value = g.from + (g.to - g.from) * ease(g.t / g.seconds);
    if (g.t < g.seconds) return;
    this.value = g.to;
    if (g.to === shut && Number.isFinite(this.limits[0])) { this.playing = false; this.stopped = true; this.leg = null; }
    else if (g.t >= g.seconds + g.hold) this.leg = null;
  }

  /** Whether the fingers are on the object. */
  get closed() { return this.motion.kind === "swing" && Math.abs(this.value - (this.motion.close ?? 0)) < 1e-6; }
}
