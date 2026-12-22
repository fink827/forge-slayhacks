// The moving machine on the front page. Plain three.js and nothing else, so that a phone has little to fetch; React draws
// none of its frames. The solids, how they come apart, what turns about which line and how fast against what are FORGE's
// own (backend/scripts/home_machines.py writes them from the build); this file only draws them and counts the time.
import {
  NeutralToneMapping, AmbientLight, BackSide, BoxGeometry, BufferAttribute, BufferGeometry, Color, DirectionalLight, EdgesGeometry, Group,
  LineBasicMaterial, LineSegments, MathUtils, Matrix4, Mesh, MeshBasicMaterial, MeshStandardMaterial, PCFSoftShadowMap, PerspectiveCamera, PlaneGeometry,
  PMREMGenerator, Scene, ShaderMaterial, ShadowMaterial, Vector3, WebGLRenderer, type Material, type Texture,
} from "three";

type V3 = [number, number, number];
interface Run {
  kind: "turn" | "swing"; unit_per_s: number | null; open: number | null; close: number | null;
  ground: { direction: V3; up: V3; mm_per_unit: number } | null;
  object: { size: V3; center: V3; axes: [V3, V3, V3] } | null;
  groups: { components: string[]; origin: V3; axis: V3; per_unit: number; mesh: string[] | null }[];
}
interface Head {
  bbox: { min: V3; max: V3; size: V3 }; motion: Run;
  explode: { component: string; direction: V3; distance: number }[];
  shapes: { lo: V3; step: V3; p: [number, number]; i: [number, number]; e: [number, number] }[];
  parts: { name: string; part: string; kind: "made" | "purchased"; color: string; painted?: boolean; shape: number; at: number[] }[];
}
/** How a machine is looked at: the camera's angle round it and above it, how much of the frame it fills, and which parts
 *  are drawn see-through because what moves is behind them. */
export interface Look { az: number; el: number; fill: number; glass?: string[]; /** Degrees a second its first shaft turns where the design gives no speed. */ shown?: number;
  /** How far the picture is moved to have the machine in its middle: of its width and its height. */ at?: number[] }

interface Solid { node: Group; own: Matrix4; turn: Run["groups"][number] | null; out: Vector3; far: number; late: number }
interface Machine { root: Group; solids: Solid[]; mats: { m: Material; opacity: number }[]; run: Run; look: Look; radius: number; centre: Vector3; floor: number; block: Group | null; /** Of each solid: its part. */ names: string[] }

const ease = (x: number) => { const t = Math.min(Math.max(x, 0), 1); return t * t * (3 - 2 * t); };
export const MOVES = "#f0692d";
/** Seconds: to come apart, to go together (a visitor's own, slower, to be watched), to show one machine running. */
const APART = 1.1, TOGETHER = 1.7, MINE = 2.6, SHOW = 9;

/** One machine's file as solids. Equal parts (screws) share one geometry. */
function read(file: ArrayBuffer, look: Look): Machine {
  const n = new DataView(file).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 4, n))) as Head;
  const u16 = ([at, size]: [number, number]) => new Uint16Array(file, 4 + n + at, size);
  const shapes = head.shapes.map((s) => {
    const points = (q: Uint16Array) => {
      const out = new Float32Array(q.length);
      for (let k = 0; k < q.length; k++) out[k] = s.lo[k % 3] + q[k] * s.step[k % 3];
      return new BufferAttribute(out, 3);
    };
    const solid = new BufferGeometry();
    solid.setAttribute("position", points(u16(s.p)));
    solid.setIndex(new BufferAttribute(u16(s.i), 1));
    solid.computeVertexNormals();
    const lines = new BufferGeometry();
    lines.setAttribute("position", points(u16(s.e)));
    return { solid, lines };
  });
  const { min, max } = head.bbox, centre = new Vector3(...min).add(new Vector3(...max)).multiplyScalar(0.5);
  const radius = new Vector3(...max).sub(new Vector3(...min)).length() / 2;
  const root = new Group(), mats: Machine["mats"] = [], solids: Solid[] = [], byLook = new Map<string, { m: MeshStandardMaterial; l: LineBasicMaterial }>();
  const furthest = Math.max(...head.explode.map((e) => e.distance), 1);
  for (const p of head.parts) {
    const turn = head.motion.groups.find((g) => g.components.includes(p.name)) ?? null;
    // the printed parts that move wear the accent, so that the eye finds them, unless somebody chose a colour for them; every other colour is the part's own
    const glass = (look.glass?.includes(p.part) ?? false) && head.motion.groups.some((g) => g.components.length), color = turn && p.kind === "made" && !p.painted ? MOVES : p.color, key = `${color} ${p.kind} ${glass}`;
    let mat = byLook.get(key);
    if (!mat) {
      const bought = p.kind === "purchased", opacity = glass ? 0.16 : 1;
      mat = {
        m: new MeshStandardMaterial({ color, metalness: bought ? 0.6 : 0.05, roughness: bought ? 0.4 : 0.62, envMapIntensity: color === MOVES ? 0.42 : 0.7,
          transparent: glass, opacity, depthWrite: !glass, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }),
        l: new LineBasicMaterial({ color: glass ? "#8d877e" : "#141312", transparent: true, opacity: glass ? 0.4 : 0.5 }),
      };
      byLook.set(key, mat);
      mats.push({ m: mat.m, opacity }, { m: mat.l, opacity: mat.l.opacity });
    }
    const node = new Group(), mesh = new Mesh(shapes[p.shape].solid, mat.m);
    mesh.castShadow = !glass; mesh.receiveShadow = !glass;
    node.add(mesh, new LineSegments(shapes[p.shape].lines, mat.l));
    node.matrixAutoUpdate = false;
    root.add(node);
    const e = head.explode.find((x) => x.component === p.name), m = p.at;
    solids.push({ node, turn,
      own: new Matrix4().set(m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[8], m[9], m[10], m[11], 0, 0, 0, 1),
      out: new Vector3(...(e?.direction ?? [0, 0, 1])), far: e?.distance ?? 0, late: (e?.distance ?? 0) / furthest });
  }
  // what the gripper is asked to hold: a plain block as wide as the design says, not one of its parts
  let block: Group | null = null;
  const o = head.motion.object;
  if (o) {
    const box = new BoxGeometry(...o.size), m = new MeshStandardMaterial({ color: "#8fa3b0", transparent: true, opacity: 0.85, roughness: 0.6 });
    const l = new LineBasicMaterial({ color: "#1c2226", transparent: true, opacity: 0.8 });
    block = new Group();
    const mesh = new Mesh(box, m);
    mesh.castShadow = true;
    block.add(mesh, new LineSegments(new EdgesGeometry(box), l));
    block.matrixAutoUpdate = false;
    block.matrix.makeBasis(new Vector3(...o.axes[0]), new Vector3(...o.axes[1]), new Vector3(...o.axes[2])).setPosition(...o.center);
    root.add(block);
    mats.push({ m, opacity: 0.85 }, { m: l, opacity: 0.8 });
  }
  return { root, solids, mats, run: head.motion, look, radius, centre, floor: min[2], block, names: head.parts.map((p) => p.part) };
}

const GRID = {
  vertexShader: "varying vec2 at; void main() { at = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
  fragmentShader: `varying vec2 at; uniform vec2 gone; uniform float reach; uniform float shown;
    float line(vec2 p, float cell, float w) { vec2 q = p / cell, d = fwidth(q) * w; vec2 g = abs(fract(q - 0.5) - 0.5) / d; return 1.0 - min(min(g.x, g.y), 1.0); }
    void main() {
      vec2 p = at - gone; float far = 1.0 - smoothstep(0.25, 1.0, length(at) / reach);
      float a = max(line(p, 10.0, 0.8) * 0.055, line(p, 50.0, 1.1) * 0.15) * far * shown;
      gl_FragColor = vec4(0.72, 0.69, 0.64, a);
    }`,
};

/** The files are gzip themselves: a server compresses text, not these. A browser too old for this keeps the picture. */
async function unpacked(b: ArrayBuffer): Promise<ArrayBuffer> {
  const head = new Uint8Array(b, 0, 2);
  if (head[0] !== 0x1f || head[1] !== 0x8b) return b;
  return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}

/** Three plain lamps in a dark room, for the metal to mirror. The machine page uses it too, so that a machine looks the same there. */
export function lampRoom(gl: WebGLRenderer): Texture {
  const room = new Scene(), lamp = (color: string, power: number, size: V3, at: V3) => {
    const m = new Mesh(new BoxGeometry(...size), new MeshBasicMaterial({ color: new Color(color).multiplyScalar(power) }));
    m.position.set(...at); room.add(m);
  };
  room.add(new Mesh(new BoxGeometry(40, 40, 40), new MeshBasicMaterial({ color: "#3a3734", side: BackSide })));
  lamp("#ffffff", 4, [14, 14, 0.2], [0, 0, 14]); lamp("#ffffff", 7, [0.2, 16, 5], [14, -6, 4]); lamp("#ffd7b5", 5, [0.2, 16, 5], [-14, 4, 4]);
  const pmrem = new PMREMGenerator(gl), out = pmrem.fromScene(room, 0.03).texture;
  pmrem.dispose();
  return out;
}

export interface StageEvents { onShown: (id: string) => void; onTurn?: () => void }

export class Stage {
  private readonly gl: WebGLRenderer;
  private readonly scene = new Scene();
  private readonly camera = new PerspectiveCamera(30, 1, 1, 10000);
  private readonly light = new DirectionalLight("#fff4ea", 1.35);
  private readonly grid: Mesh<PlaneGeometry, ShaderMaterial>;
  private readonly floor: Mesh<PlaneGeometry, ShadowMaterial>;
  private readonly files = new Map<string, Promise<Machine>>();
  private now: { id: string; m: Machine } | null = null;
  private next: { id: string; m: Machine } | null = null;
  private frame = 0;
  private last = 0;
  /** What the machine's motion has counted: degrees, or a place between open (0) and closed (1). */
  private value = 0;
  private shown = 0;      // seconds
  /** 0 together, 1 apart. */
  private apart = 0;
  private az = 0;
  private el = 0;
  private sway = 0;
  private held = false;
  running = false;
  /** Another machine takes over after a while, until the visitor takes hold of one. */
  touring = true;

  constructor(private readonly canvas: HTMLCanvasElement, private readonly looks: Record<string, Look>, private readonly on: StageEvents,
    /** The folder of the machines' files. */
    private readonly from = "/home/") {
    this.gl = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
    this.gl.setClearColor(0, 0);
    this.gl.toneMapping = NeutralToneMapping;
    this.gl.toneMappingExposure = 0.8;
    this.gl.shadowMap.enabled = true;
    this.gl.shadowMap.type = PCFSoftShadowMap;
    this.camera.up.set(0, 0, 1);
    this.scene.environment = lampRoom(this.gl);
    this.light.castShadow = true;
    this.light.shadow.mapSize.set(1024, 1024);
    this.light.shadow.radius = 5;
    const rim = new DirectionalLight("#ffc9a3", 0.9);
    rim.position.set(-120, 90, 40);
    this.scene.add(new AmbientLight("#ffffff", 0.25), this.light, this.light.target, rim);
    this.grid = new Mesh(new PlaneGeometry(1, 1), new ShaderMaterial({ ...GRID, transparent: true, depthWrite: false, uniforms: { gone: { value: [0, 0] }, reach: { value: 1 }, shown: { value: 1 } } }));
    this.floor = new Mesh(new PlaneGeometry(1, 1), new ShadowMaterial({ opacity: 0.5 }));
    this.floor.receiveShadow = true;
    this.scene.add(this.grid, this.floor);
  }

  load(id: string): Promise<Machine> {
    let p = this.files.get(id);
    if (!p) {
      p = fetch(`${this.from}${id}.bin`).then(async (r) => { if (!r.ok) throw new Error(`status ${r.status}`); return read(await unpacked(await r.arrayBuffer()), this.looks[id]); });
      this.files.set(id, p);
      p.catch(() => this.files.delete(id));
    }
    return p;
  }

  private static readonly MINE: Look = { az: -54, el: 28, fill: 1.15, glass: ["front"] };
  /** A visitor's own machine, just built and placed: it goes together here from its parts. It stands still: what it can do is being checked. */
  async mine(file: ArrayBuffer) {
    const m = read(await unpacked(file), Stage.MINE), old = this.own;
    if (this.gone) return;
    m.run.unit_per_s = 0;
    this.own = m;
    if (!this.now || !this.running || this.apart >= 1) { this.put("mine", m, this.running ? 1 : 0); this.coming = this.running; } else this.next = { id: "mine", m };
    if (old) this.drop(old);
    this.draw();
    if (this.running) { this.last = performance.now(); this.tick(); }
  }
  private own: Machine | null = null;
  private drop(m: Machine) { m.root.traverse((x) => { if (x instanceof Mesh || x instanceof LineSegments) x.geometry.dispose(); }); m.mats.forEach((x) => x.m.dispose()); }

  /** The machine to show. The one on screen comes apart and this one goes together in its place; at once where nothing is to move. */
  async show(id: string, still = false) {
    const m = await this.load(id);
    if (this.gone || this.now?.id === id) return;
    if (!this.now || still || !this.running) { this.put(id, m, 0); this.coming = false; }
    else this.next = { id, m };
    this.draw();
    if (this.running) { this.last = performance.now(); this.tick(); }     // it was started before there was anything to run
  }

  private put(id: string, m: Machine, apart: number) {
    if (this.now) this.scene.remove(this.now.m.root);
    this.now = { id, m }; this.next = null;
    this.value = 0; this.shown = 0; this.apart = apart; this.sway = 0;
    this.az = m.look.az; this.el = m.look.el;
    this.scene.add(m.root);
    const size = m.radius * 14;
    for (const x of [this.grid, this.floor]) { x.scale.set(1, 1, 1); x.geometry.dispose(); x.geometry = new PlaneGeometry(size, size); x.position.set(m.centre.x, m.centre.y, m.floor - 0.05); }
    this.grid.material.uniforms.reach.value = m.radius * 3.4;
    this.light.target.position.copy(m.centre);
    this.light.position.copy(m.centre).add(new Vector3(0.45, -0.6, 1.25).multiplyScalar(m.radius * 3));
    const s = this.light.shadow.camera, w = m.radius * 2.1;
    s.left = s.bottom = -w; s.right = s.top = w; s.near = 1; s.far = m.radius * 9; s.updateProjectionMatrix();
    this.light.shadow.normalBias = m.radius * 0.006;
    this.on.onShown(id);
  }

  /** The machine on screen as it was when it was first shown. */
  again() { if (this.now) this.put(this.now.id, this.now.m, 0); }

  /** Where in the canvas the machine stands: the middle of this box, as large as the box allows. */
  private box = { x: 0, y: 0, w: 1, h: 1 };
  private size = { w: 0, h: 0 };
  private sharp = 1;
  place(width: number, height: number, box: { x: number; y: number; w: number; h: number }, sharp: number) {
    this.box = box; this.size = { w: width, h: height };
    this.sharp = sharp;
    this.gl.setPixelRatio(sharp * this.coarse);
    this.gl.setSize(width, height, false);
    this.draw();
  }

  private aim() {
    const m = this.now!.m, { w, h } = this.size, { box } = this;
    const d = m.radius * 6.5, az = MathUtils.degToRad(this.az + this.sway), el = MathUtils.degToRad(this.el);
    this.camera.position.set(Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el)).multiplyScalar(d).add(m.centre);
    this.camera.lookAt(m.centre);
    this.camera.near = d / 20; this.camera.far = d * 6;
    this.camera.aspect = w / h;
    // the distance stays, so the picture has the same depth in every window; the angle is what fits the box
    this.camera.fov = 2 * MathUtils.radToDeg(Math.atan((h * m.radius) / (Math.min(box.w, box.h) * m.look.fill * d)));
    this.camera.setViewOffset(w, h, w / 2 - (box.x + box.w / 2), h / 2 - (box.y + box.h / 2), w, h);
    this.camera.updateProjectionMatrix();
  }

  private readonly t = new Matrix4();
  private readonly r = new Matrix4();
  private readonly v = new Vector3();
  private pose() {
    const m = this.now!.m, { run } = m;
    const angle = run.kind === "turn" ? this.value : MathUtils.lerp(run.open ?? 0, run.close ?? 0, this.value);
    for (const s of m.solids) {
      // what is furthest out leaves last and comes home first
      const k = this.apart <= 0 ? 0 : ease(this.apart * 1.35 - 0.35 * s.late);
      s.node.matrix.copy(s.own);
      if (s.turn && angle) {
        const o = s.turn.origin;
        this.t.makeTranslation(...o);
        this.r.makeRotationAxis(this.v.set(...s.turn.axis).normalize(), MathUtils.degToRad(angle * s.turn.per_unit));
        this.t.multiply(this.r).multiply(this.r.makeTranslation(-o[0], -o[1], -o[2]));
        s.node.matrix.premultiply(this.t);
      }
      if (k) s.node.matrix.premultiply(this.t.makeTranslation(s.out.x * s.far * k, s.out.y * s.far * k, s.out.z * s.far * k));
      s.node.matrixWorldNeedsUpdate = true;
    }
    if (run.ground) {
      const g = run.ground, at = this.value * g.mm_per_unit;
      this.grid.material.uniforms.gone.value = [(g.direction[0] * at) % 50, (g.direction[1] * at) % 50];
    } else this.grid.material.uniforms.gone.value = [0, 0];
    const seen = this.next || this.coming ? 1 - ease((this.apart - 0.45) / 0.5) : 1;
    for (const x of m.mats) {
      const see = x.opacity < 1 || seen < 1;
      if (x.m.transparent !== see) { x.m.transparent = see; x.m.needsUpdate = true; }
      x.m.opacity = x.opacity * seen;
    }
    this.floor.material.opacity = 0.5 * seen;
    m.root.visible = seen > 0.01;       // what has faded would still hide the grid behind it
  }

  /** The machine on screen has just taken over and is still going together. */
  private coming = false;

  private step = (t: number) => {
    this.frame = 0;
    if (!this.now || this.gone) return;
    const dt = Math.min((t - this.last) / 1000, 0.1), { m } = this.now;
    if (this.running) this.pace(t - this.last);
    this.last = t;
    if (this.running) {
      this.shown += dt;
      if (this.next) {
        this.apart = Math.min(1, this.apart + dt / APART);
        if (this.apart >= 1) { const n = this.next; this.put(n.id, n.m, 1); this.coming = true; }
      } else if (this.apart > 0) {
        this.apart = Math.max(0, this.apart - dt / (this.now.id === "mine" ? MINE : TOGETHER));
        if (!this.apart) { this.coming = false; this.shown = 0; }
      }
      if (!this.apart || this.next) this.move(m, dt);
      if (!this.held && (this.touring || this.now.id === "mine")) this.sway = 11 * Math.sin(this.shown * 0.35);
      if (this.touring && !this.next && !this.apart && this.shown > SHOW) { this.shown = 0; this.on.onTurn?.(); }
    }
    this.draw();
    if (this.running) this.tick();
  };

  private move(m: Machine, dt: number) {
    const r = m.run;
    if (r.kind === "turn") { this.value += (r.unit_per_s ?? m.look.shown ?? 120) * dt; return; }
    // open, close on the object, hold, open again
    const at = this.shown % 4.2;
    this.value = at < 1.4 ? ease(at / 1.4) : at < 2.5 ? 1 : at < 3.6 ? 1 - ease((at - 2.5) / 1.1) : 0;
  }

  /** On a slow device: first fewer pixels, then a pause after every picture, so that the page itself always answers. */
  private gaps: number[] = [];
  private coarse = 1;
  private rest = 0;
  private pace(gap: number) {
    if (gap > 2000) return;                     // the tab was away
    this.gaps.push(gap - this.rest);
    if (this.gaps.length < 8) return;
    const mean = this.gaps.reduce((a, b) => a + b, 0) / this.gaps.length;
    this.gaps = [];
    if (mean < 45) return;
    if (this.coarse > 0.5) { this.coarse *= 0.7; this.place(this.size.w, this.size.h, this.box, this.sharp); } else this.rest = Math.min(400, mean);
  }
  private tick() {
    if (this.frame || this.wait) return;
    if (!this.rest) { this.frame = requestAnimationFrame(this.step); return; }
    this.wait = window.setTimeout(() => { this.wait = 0; this.frame = requestAnimationFrame(this.step); }, this.rest);
  }
  private wait = 0;
  draw() {
    if (!this.now || !this.size.w || this.gone) return;
    this.pose(); this.aim();
    this.gl.render(this.scene, this.camera);
  }

  play() { if (this.running) return; this.running = true; this.last = performance.now(); this.tick(); }
  pause() { this.running = false; cancelAnimationFrame(this.frame); window.clearTimeout(this.wait); this.frame = this.wait = 0; }
  /** Turned by hand: from then on the view is the visitor's. */
  turn(dx: number, dy: number) {
    this.az += this.sway - dx * 0.4; this.sway = 0; this.held = true; this.touring = false;
    this.el = MathUtils.clamp(this.el + dy * 0.3, 4, 80);
    if (!this.running) this.draw();
  }

  /** What is on screen, for the browser tests and the still pictures. */
  get state() { return { id: this.now?.id ?? null, value: this.value, apart: this.apart, running: this.running }; }
  /** For the pictures: the machine and its shadow alone. */
  set bare(on: boolean) { this.grid.visible = !on; }
  set still(v: { value: number; apart: number }) { this.value = v.value; this.apart = v.apart; this.draw(); }

  private gone = false;
  dispose() {
    this.pause(); this.gone = true;
    for (const p of this.files.values()) void p.then((m) => this.drop(m), () => undefined);
    if (this.own) this.drop(this.own);
    this.scene.environment?.dispose();
    this.gl.dispose();
  }
}
