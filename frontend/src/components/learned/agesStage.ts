// The machines of "the same request at every age", side by side. One canvas lies behind all of them and one WebGL context
// draws each into its own window of it, from the same side and at the same scale, so that they can be compared. Plain
// three.js; it only draws and counts the time. The solids and what turns about which line are FORGE's own.
import {
  AmbientLight, BufferAttribute, BufferGeometry, DirectionalLight, Group, LineBasicMaterial, LineSegments, MathUtils, Matrix4, Mesh,
  MeshStandardMaterial, NeutralToneMapping, PCFSoftShadowMap, PerspectiveCamera, PlaneGeometry, Scene, ShadowMaterial, Vector3, WebGLRenderer,
  type Texture,
} from "three";
import { lampRoom, MOVES } from "@/lib/stage";
import type { AgeSolids } from "@/lib/learned";

export interface Window { x: number; y: number; w: number; h: number }
interface Turning { node: Group; own: Matrix4; origin: Vector3; axis: Vector3; perUnit: number }
interface Machine { scene: Scene; light: DirectionalLight; turning: Turning[]; perSecond: number; min: Vector3; max: Vector3 }

/** Degrees a second a machine's fastest part turns on screen. */
const SHOWN = 100;

function assemble(s: AgeSolids, focus: string[], room: Texture): Machine {
  const scene = new Scene(), min = new Vector3(...s.bbox.min), max = new Vector3(...s.bbox.max);
  scene.environment = room;
  const shapes = s.shapes.map((x) => {
    const solid = new BufferGeometry(), lines = new BufferGeometry();
    solid.setAttribute("position", new BufferAttribute(x.points, 3));
    solid.setIndex(new BufferAttribute(x.triangles, 1));
    solid.computeVertexNormals();
    lines.setAttribute("position", new BufferAttribute(x.lines, 3));
    return { solid, lines };
  });
  const turning: Turning[] = [];
  for (const p of s.parts) {
    // the parts FORGE's reason names wear the accent and the rest steps back, as in the other 3D views
    const on = focus.includes(p.part), dim = focus.length > 0 && !on;
    const mesh = new Mesh(shapes[p.shape].solid, new MeshStandardMaterial({
      color: on ? MOVES : p.color, metalness: p.bought ? 0.6 : 0.05, roughness: p.bought ? 0.4 : 0.62, envMapIntensity: on ? 0.42 : 0.7,
      transparent: dim, opacity: dim ? 0.2 : 1, depthWrite: !dim, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
    mesh.castShadow = mesh.receiveShadow = !dim;
    const node = new Group();
    node.name = p.part; node.userData.focus = on;
    node.add(mesh, new LineSegments(shapes[p.shape].lines, new LineBasicMaterial({ color: on ? "#3a1605" : "#141312", transparent: true, opacity: dim ? 0.2 : 0.55 })));
    node.matrixAutoUpdate = false;
    const m = p.at;
    node.matrix.set(m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[8], m[9], m[10], m[11], 0, 0, 0, 1);
    scene.add(node);
    for (const g of s.run?.groups ?? []) if (g.components.includes(p.name))
      turning.push({ node, own: node.matrix.clone(), origin: new Vector3(...g.origin), axis: new Vector3(...g.axis).normalize(), perUnit: MathUtils.degToRad(g.per_unit) });
  }
  const r = max.clone().sub(min).length() / 2, centre = min.clone().add(max).multiplyScalar(0.5);
  const light = new DirectionalLight("#fff4ea", 1.35), rim = new DirectionalLight("#ffc9a3", 0.9);
  light.target.position.copy(centre);
  light.position.copy(centre).add(new Vector3(0.45, -0.6, 1.25).multiplyScalar(r * 3));
  light.castShadow = true;
  light.shadow.mapSize.set(1024, 1024); light.shadow.radius = 5; light.shadow.normalBias = r * 0.006;
  const c = light.shadow.camera, w = r * 1.6;
  c.left = c.bottom = -w; c.right = c.top = w; c.near = 1; c.far = r * 9; c.updateProjectionMatrix();
  // a shadow is drawn again only where something turns
  light.shadow.autoUpdate = turning.length > 0; light.shadow.needsUpdate = true;
  rim.position.set(-120, 90, 40);
  const floor = new Mesh(new PlaneGeometry(r * 8, r * 8), new ShadowMaterial({ opacity: 0.5 }));
  floor.position.set(centre.x, centre.y, min.z - 0.05); floor.receiveShadow = true;
  scene.add(new AmbientLight("#ffffff", 0.3), light, light.target, rim, floor);
  return { scene, light, turning, perSecond: SHOWN / Math.max(...turning.map((t) => Math.abs(t.perUnit) * MathUtils.RAD2DEG), 1e-9), min, max };
}

export class AgesStage {
  private readonly gl: WebGLRenderer;
  private readonly room: Texture;
  private readonly camera = new PerspectiveCamera(24, 1, 1, 10000);
  private machines: (Machine | null)[] = [];
  private windows: (Window | null)[] = [];
  private size = { w: 0, h: 0 };
  private frame = 0;
  private last = 0;
  private time = 0;
  private turned = 0;
  private look = { az: -55, el: 26 };
  private gone = false;
  /** Pictures drawn so far, and the time the last sixty took on average: for the browser tests. */
  readonly seen = { frames: 0, ms: 0 };

  constructor(readonly canvas: HTMLCanvasElement) {
    this.gl = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
    this.gl.setClearColor(0, 0);
    this.gl.toneMapping = NeutralToneMapping; this.gl.toneMappingExposure = 0.8;
    this.gl.shadowMap.enabled = true; this.gl.shadowMap.type = PCFSoftShadowMap;
    this.gl.autoClear = false;
    this.room = lampRoom(this.gl);
    this.camera.up.set(0, 0, 1);
  }

  /** One entry for each age; null where nothing was built. */
  show(solids: ({ solids: AgeSolids; focus: string[] } | null)[], look: { az: number; el: number }) {
    this.machines.forEach((m) => m && this.drop(m));
    this.machines = solids.map((s) => s && assemble(s.solids, s.focus, this.room));
    this.look = look; this.turned = 0; this.time = 0;
    this.draw();
  }
  place(w: number, h: number, windows: (Window | null)[]) {
    this.windows = windows;
    const sharp = Math.min(devicePixelRatio || 1, 2) * this.coarse;
    if (w !== this.size.w || h !== this.size.h || sharp !== this.gl.getPixelRatio()) { this.size = { w, h }; this.gl.setPixelRatio(sharp); this.gl.setSize(w, h, false); }
    this.draw();
  }
  turn(degrees: number) { this.turned -= degrees; if (!this.frame) this.draw(); }
  play() { if (!this.frame && !this.gone) { this.last = performance.now(); this.frame = requestAnimationFrame(this.step); } }
  pause() { cancelAnimationFrame(this.frame); this.frame = 0; }

  /** On a slow device, fewer pixels. */
  private coarse = 1;
  private gaps: number[] = [];
  private step = (t: number) => {
    const gap = t - this.last;
    this.last = t; this.time += Math.min(gap / 1000, 0.1);
    if (gap < 2000 && this.gaps.push(gap) === 60) {
      const ms = this.seen.ms = this.gaps.reduce((a, b) => a + b, 0) / 60;
      this.gaps = [];
      if (ms > 40 && this.coarse > 0.5) { this.coarse *= 0.7; this.place(this.size.w, this.size.h, this.windows); }
    }
    this.draw();
    this.frame = requestAnimationFrame(this.step);
  };

  private readonly m = new Matrix4();
  private readonly r = new Matrix4();
  private draw() {
    const there = this.machines.filter((m) => m !== null);
    if (this.gone || !this.size.w) return;
    this.gl.setScissorTest(false);
    this.gl.clear();
    if (!there.length) return;
    this.gl.setScissorTest(true);
    // one distance and one angle for all: what is larger on screen is larger
    const radius = Math.max(...there.map((m) => m.max.clone().sub(m.min).length() / 2)), tall = Math.max(...there.map((m) => m.max.z - m.min.z));
    const az = MathUtils.degToRad(this.look.az + this.turned + 14 * Math.sin(this.time * 0.4)), el = MathUtils.degToRad(this.look.el);
    const d = radius * 6, way = new Vector3(Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el));
    this.machines.forEach((m, i) => {
      const at = this.windows[i];
      if (!m || !at) return;
      for (const t of m.turning) {
        this.m.makeTranslation(t.origin).multiply(this.r.makeRotationAxis(t.axis, this.time * m.perSecond * t.perUnit));
        t.node.matrix.copy(this.m.multiply(this.r.makeTranslation(-t.origin.x, -t.origin.y, -t.origin.z))).multiply(t.own);
        t.node.matrixWorldNeedsUpdate = true;
      }
      const to = new Vector3((m.min.x + m.max.x) / 2, (m.min.y + m.max.y) / 2, m.min.z + tall / 2);
      this.camera.position.copy(way).multiplyScalar(d).add(to);
      this.camera.lookAt(to);
      this.camera.near = d / 20; this.camera.far = d * 6; this.camera.aspect = at.w / at.h;
      this.camera.fov = 2 * MathUtils.radToDeg(Math.atan((at.h * radius * (at.w < at.h * 1.3 ? 0.97 : 0.86)) / (Math.min(at.w, at.h) * d)));
      this.camera.updateProjectionMatrix();
      const y = this.size.h - at.y - at.h;
      this.gl.setViewport(at.x, y, at.w, at.h);
      this.gl.setScissor(at.x, y, at.w, at.h);
      this.gl.render(m.scene, this.camera);
    });
    this.seen.frames++;
  }
  /** For the browser tests: per age, the parts pointed at and whether anything turns. */
  get state() {
    return this.machines.map((m) => m && { focus: [...new Set(m.scene.children.filter((x) => x.userData.focus).map((x) => x.name))].sort(), turns: m.turning.length > 0 });
  }

  private drop(m: Machine) {
    m.scene.traverse((x) => { if (x instanceof Mesh || x instanceof LineSegments) { x.geometry.dispose(); x.material.dispose(); } });
    m.light.shadow.map?.dispose();
  }
  dispose() {
    this.pause(); this.gone = true;
    this.machines.forEach((m) => m && this.drop(m));
    this.room.dispose(); this.gl.dispose();
  }
}
