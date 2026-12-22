// Where the preview of a machine's program is. The program's moves and their times are the server's
// (forge/systems/drive.py, "play"), made of the numbers the program is written from; this file works out how far along
// each move is, what every motor has turned by then, and where a base on wheels has got to. No slip and no load.
import type { DriveMove, DrivePlay } from "./drive";

/** The share of a move's steps sent after `t` seconds: the program speeds up, holds and slows down the same way. */
export function share(move: DriveMove, t: number): number {
  const n = Math.max(...(move.steps ?? [0]).map(Math.abs));
  if (!n || !move.accel || !move.rate) return move.s ? Math.min(Math.max(t / move.s, 0), 1) : 1;
  const a = move.accel, ramp = Math.min(move.rate / a, Math.sqrt(n / a)), v = Math.min(move.rate, a * ramp);
  const whole = 2 * ramp + Math.max(n - a * ramp * ramp, 0) / v;
  const at = Math.min(Math.max(t / move.s, 0), 1) * whole;
  if (at < ramp) return (a * at * at) / 2 / n;
  if (at > whole - ramp) return 1 - (a * (whole - at) ** 2) / 2 / n;
  return ((a * ramp * ramp) / 2 + v * (at - ramp)) / n;
}

export interface PlayNow {
  /** The move or wait at work, as its place in the timeline. */
  index: number; move: DriveMove;
  /** Each motor's pulses in the move on screen (a wait keeps the move before it): sent so far, and in all. */
  sent: number[]; of: number[];
  /** Each motor's steps since power-up, signed. */
  net: number[];
  /** A base on wheels: how far its middle has gone (mm, world) and how far it has turned (radians, to the left). */
  body: { at: [number, number, number]; heading: number };
}

export class PlayClock {
  /** Seconds into the program. */
  t = 0;
  playing = false;
  /** 1 is the program's own speed. */
  speed = 1;
  private readonly heard = new Set<() => void>();

  constructor(readonly play: DrivePlay) {}

  subscribe = (cb: () => void) => { this.heard.add(cb); return () => { this.heard.delete(cb); }; };
  private tell() { this.heard.forEach((cb) => cb()); }

  get done() { return this.t >= this.play.total_s; }
  start() { if (this.done) this.t = 0; this.playing = true; this.tell(); }
  pause() { if (!this.playing) return; this.playing = false; this.tell(); }
  again(go: boolean) { this.t = 0; this.playing = go; this.tell(); }
  setSpeed(speed: number) { this.speed = speed; this.tell(); }
  /** With reduced motion nothing runs: each press goes to the end of the next move. */
  step() {
    if (this.done) this.t = 0;
    else this.t = this.play.moves.filter((m) => m.steps?.some(Boolean)).map((m) => m.at + m.s).find((end) => end > this.t + 1e-6) ?? this.play.total_s;
    this.playing = false;
    this.tell();
  }
  /** One frame. */
  tick(dt: number) {
    if (!this.playing) return;
    this.t = Math.min(this.t + dt * this.speed, this.play.total_s);
    if (this.done) this.playing = false;
    this.tell();
  }

  now(): PlayNow {
    const { moves, ground, motors } = this.play;
    let index = 0;
    while (index < moves.length - 1 && this.t > moves[index + 1].at + 1e-9) index++;      // at its very end a move is still on screen
    const net = motors.map(() => 0);
    let sent = motors.map(() => 0), of = motors.map(() => 0);
    const at: [number, number, number] = [0, 0, 0];
    let heading = 0;
    for (let i = 0; i <= index; i++) {
      const m = moves[i];
      if (!m.steps) continue;
      const f = share(m, this.t - m.at), got = m.steps.map((s) => Math.round(s * f));
      got.forEach((v, k) => { net[k] += v; });
      sent = got.map(Math.abs); of = m.steps.map(Math.abs);
      if (!ground) continue;
      const side = (which: number) => {
        const mm = ground.side.flatMap((s, k) => (s === which ? [m.steps![k] * f * ground.mm_per_step[k]] : []));
        return mm.length ? mm.reduce((a, b) => a + b, 0) / mm.length : 0;
      };
      const left = side(-1) || (ground.track_mm ? 0 : side(0)), right = side(1) || (ground.track_mm ? 0 : side(0));
      const d = (left + right) / 2, turn = ground.track_mm ? (right - left) / ground.track_mm : 0;
      // along an arc: forward and to the left of where it pointed when the move began
      const fwd = Math.abs(turn) < 1e-9 ? d : (d / turn) * Math.sin(turn);
      const aside = Math.abs(turn) < 1e-9 ? 0 : (d / turn) * (1 - Math.cos(turn));
      const [ax, ay, az] = ground.ahead, [ux, uy, uz] = ground.up;
      const l = [uy * az - uz * ay, uz * ax - ux * az, ux * ay - uy * ax];                 // up × ahead
      const c = Math.cos(heading), s = Math.sin(heading);
      ground.ahead.forEach((a, k) => { at[k] += fwd * (a * c + l[k] * s) + aside * (l[k] * c - a * s); });
      heading += turn;
    }
    return { index, move: moves[index], sent, of, net, body: { at, heading } };
  }
}
