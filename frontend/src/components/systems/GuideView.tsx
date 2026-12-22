"use client";
import { Environment, Lightformer, OrbitControls, PerspectiveCamera } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import DrawnSignal from "@/components/DrawnSignal";
import ViewNote from "@/components/ViewNote";
import { decodeF32, decodeU32 } from "@/lib/api";
import { isScrew, type GuideScrews, type GuideStep } from "@/lib/guide";
import type { SysBuild } from "@/lib/systems";

THREE.Object3D.DEFAULT_UP.set(0, 0, 1);

const ACCENT = "#f0692d";
const FROM = new THREE.Vector3(1, -1.25, 0.8).normalize();      // the machine page's own view
const LOOK_S = 0.9, SLIDE_S = 1.7, SCREW_S = 1.0, SCREWS_S = 5;

/** What is being shown of a step: its parts going in, its screws going in, or the result. */
export type Phase = "parts" | "screws" | "done";
interface Props {
  build: SysBuild;
  /** null: the whole machine. */
  step: GuideStep | null; phase: Phase;
  /** Counts the times the phase was asked for: showing it again starts it again. */
  run: number;
  /** Reduced motion: nothing moves. The parts stand beside their place, on the line they go in along. */
  still: boolean;
  onEnd: (p: Phase) => void;
}
interface Solid { name: string; part: string; color: string; painted: boolean; bought: boolean; geometry: THREE.BufferGeometry; edges: THREE.BufferGeometry; box: THREE.Box3 }

function useSolids(build: SysBuild): Solid[] {
  const solids = useMemo(() => build.components.map((c) => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(decodeF32(c.mesh.positions), 3));
    geometry.setIndex(new THREE.BufferAttribute(decodeU32(c.mesh.indices), 1));
    geometry.computeVertexNormals(); geometry.computeBoundingBox();
    const edges = new THREE.BufferGeometry();
    edges.setAttribute("position", new THREE.BufferAttribute(decodeF32(c.mesh.edges), 3));
    return { name: c.name, part: c.part, color: c.color, painted: !!c.painted, bought: c.kind === "purchased", geometry, edges, box: geometry.boundingBox!.clone() };
  }), [build]);
  useEffect(() => () => solids.forEach((s) => { s.geometry.dispose(); s.edges.dispose(); }), [solids]);
  return solids;
}

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const v3 = (a: readonly number[]) => new THREE.Vector3(a[0], a[1], a[2]);

/** A part's way in as a function of t, 0 at the start and 1 in place: through the positions the server tested, at an even pace. */
function wayOf(path: GuideStep["path"]) {
  const keys = path.keys.map((k) => ({ move: v3(k.move), turn: new THREE.Quaternion(...k.turn) })), centre = v3(path.centre);
  const at = [0];
  for (let i = 1; i < keys.length; i++) at.push(at[i - 1] + keys[i].move.distanceTo(keys[i - 1].move) + 40 * keys[i].turn.angleTo(keys[i - 1].turn) + 1e-6);
  const all = at[at.length - 1];
  return (t: number, out = new THREE.Matrix4()) => {
    const s = THREE.MathUtils.clamp(t, 0, 1) * all;
    let i = 1;
    while (i < keys.length - 1 && at[i] < s) i++;
    const k = THREE.MathUtils.clamp((s - at[i - 1]) / (at[i] - at[i - 1]), 0, 1);
    const turn = keys[i - 1].turn.clone().slerp(keys[i].turn, k), move = keys[i - 1].move.clone().lerp(keys[i].move, k);
    return out.compose(centre.clone().add(move).sub(centre.clone().applyQuaternion(turn)), turn, new THREE.Vector3(1, 1, 1));
  };
}

/** A screw's line, from its solid: a point on the axis at the top of the head. */
interface ScrewLine { id: string; row: GuideScrews; axis: THREE.Vector3; top: THREE.Vector3; mid: THREE.Vector3 }
function screwLines(step: GuideStep | null, solids: Solid[]): ScrewLine[] {
  return (step?.screws ?? []).flatMap((row) => row.ids.flatMap((id) => {
    const s = solids.find((x) => x.part === id);
    if (!s) return [];
    const axis = v3(row.axis).normalize(), p = s.geometry.getAttribute("position"), mid = new THREE.Vector3(), v = new THREE.Vector3();
    let hi = -Infinity;
    for (let i = 0; i < p.count; i++) { v.fromBufferAttribute(p, i); mid.add(v); hi = Math.max(hi, v.dot(axis)); }
    mid.divideScalar(p.count);
    return [{ id, row, axis, mid, top: mid.clone().addScaledVector(axis, hi - mid.dot(axis)) }];
  }));
}

/** The direction to look from: one that sees the new parts arrive, with nothing that is already there in front of them.
 *  `side`: how far round toward that side (1 is straight down the line they come in along, 0 square to it).
 *  Of the directions on the side the parts come from, the one that sees the most, then the one that turns the machine the least. */
function lookFrom(out: THREE.Vector3, side: number, points: THREE.Vector3[], others: Solid[], last: THREE.Vector3): THREE.Vector3 {
  const ray = new THREE.Raycaster();
  const meshes = others.map((s) => new THREE.Mesh(s.geometry));
  let best = FROM, score = -Infinity;
  const rises = out.z < -0.7 ? [-25, -42] : out.z > 0.7 ? [30, 48] : [18, 38];
  for (const rise of rises) for (let a = 0; a < 360; a += 30) {
    const e = THREE.MathUtils.degToRad(rise), z = THREE.MathUtils.degToRad(a - 51.3);       // 51.3°: the machine page's view is one of them
    const d = new THREE.Vector3(Math.cos(e) * Math.cos(z), Math.cos(e) * Math.sin(z), Math.sin(e));
    const toward = d.dot(out);
    if (toward < 0.1) continue;
    let seen = 0;
    for (const p of points) {
      ray.set(p.clone().addScaledVector(d, 0.2), d);
      if (!ray.intersectObjects(meshes, false).length) seen++;
    }
    const s = 3 * (seen / points.length) - 1.2 * Math.abs(toward - side) + 0.45 * d.dot(last) + 0.25 * d.dot(FROM);
    if (s > score) { score = s; best = d; }
  }
  return best.clone();
}

/** A few points of some solids: the ones farthest out in a handful of directions, and the middle. */
function outline(solids: Solid[]): THREE.Vector3[] {
  const out: THREE.Vector3[] = [], v = new THREE.Vector3();
  for (const d of [[1, 1, 1], [-1, 1, 1], [1, -1, 1], [-1, -1, 1], [1, 1, -1], [-1, 1, -1], [1, -1, -1], [-1, -1, -1]]) {
    let far = -Infinity; const at = new THREE.Vector3();
    for (const s of solids) {
      const p = s.geometry.getAttribute("position");
      for (let i = 0; i < p.count; i += 3) { v.fromBufferAttribute(p, i); const k = v.x * d[0] + v.y * d[1] + v.z * d[2]; if (k > far) { far = k; at.copy(v); } }
    }
    if (far > -Infinity) out.push(at);
  }
  return out;
}

interface Shot { from: THREE.Vector3; target: THREE.Vector3; radius: number }

function Scene({ build, step, phase, run, still, onEnd }: Props) {
  const solids = useSolids(build);
  const { camera, controls, size, invalidate } = useThree() as unknown as {
    camera: THREE.PerspectiveCamera; controls: OrbitControlsImpl | null; size: { width: number; height: number }; invalidate: () => void };

  const fresh = useMemo(() => new Set(step ? [...step.parts, ...step.with] : []), [step]);
  const lines = useMemo(() => screwLines(step, solids), [step, solids]);
  const way = useMemo(() => (step ? wayOf(step.path) : null), [step]);
  const there = useMemo(() => new Set(step ? [...step.here, ...fresh] : solids.map((s) => s.part)), [step, fresh, solids]);
  const perScrew = Math.min(SCREW_S, SCREWS_S / Math.max(lines.length, 1));
  const length = phase === "parts" ? SLIDE_S + 0.35 * Math.max(0, (step?.path.keys.length ?? 2) - 2) : phase === "screws" ? perScrew * lines.length : 0;

  const last = useRef(FROM.clone());
  const at = phase === "done" ? (lines.length ? "screws" : "parts") : phase;      // the result is looked at from where the work was
  const shot = useMemo<Shot>(() => {
    const boxOf = (of: Solid[]) => of.reduce((b, s) => b.union(s.box), new THREE.Box3());
    const shown = solids.filter((s) => there.has(s.part));
    const machine = boxOf(shown), all = machine.getSize(new THREE.Vector3()).length() / 2;
    if (!step || !way) return { from: FROM, target: machine.getCenter(new THREE.Vector3()), radius: all };
    const box = new THREE.Box3();
    let from: THREE.Vector3;
    if (at === "screws") {
      const points = lines.flatMap((l) => [l.top.clone().addScaledVector(l.axis, 0.3), l.top.clone().addScaledVector(l.axis, l.row.travel_mm + 4)]);
      points.forEach((p) => box.expandByPoint(p));
      from = lookFrom(lines[0].axis, 0.6, points, shown.filter((s) => !isScrew(s.part)), last.current);
    } else {
      const moving = solids.filter((s) => fresh.has(s.part)), o = outline(moving);
      const points = [0, 0.5].flatMap((t) => { const m = way(t); return o.map((p) => p.clone().applyMatrix4(m)); });
      from = lookFrom(v3(step.from), 0.35, [...points, ...o], solids.filter((s) => step.here.includes(s.part) && !isScrew(s.part)), last.current);
      [...o, ...points].forEach((p) => box.expandByPoint(p));
    }
    // near enough to see the work, far enough to see where on the machine it is
    const work = box.getSize(new THREE.Vector3()).length() / 2, at_ = box.getCenter(new THREE.Vector3()), middle = machine.getCenter(new THREE.Vector3());
    const radius = Math.max(work * 1.08, Math.min(0.85 * all, work * 3.2));
    const aside = Math.min(0.5 * at_.distanceTo(middle), Math.max(0, radius - work * 1.15));      // toward the middle of the machine, the work still in the picture
    return { from, target: at_.addScaledVector(middle.sub(at_).normalize(), aside), radius };
  }, [solids, there, fresh, step, way, lines, at]);

  // ---- the picture at a moment, without a render for each
  const groups = useRef(new Map<string, THREE.Group>());
  const key = useRef<THREE.Mesh>(null), rail = useRef<THREE.LineSegments>(null);
  const [m4] = useState(() => new THREE.Matrix4());
  const pose = useCallback((t: number) => {
    if (key.current) key.current.visible = false;
    if (rail.current) rail.current.visible = phase !== "done" && (still || t < 1);
    if (!step || !way) return;
    for (const id of fresh) {
      for (const s of solids) if (s.part === id) { const g = groups.current.get(s.name); if (g) { g.matrix.copy(phase === "parts" ? way(t, m4) : m4.identity()); g.matrixWorldNeedsUpdate = true; } }
    }
    let busy: { l: ScrewLine; out: number; turn: number } | null = null;
    lines.forEach((l, i) => {
      const k = phase === "done" ? 1 : phase === "parts" ? 0 : still ? 0 : THREE.MathUtils.clamp(t * lines.length - i, 0, 1);
      const out = (1 - ease(k)) * l.row.travel_mm, turn = -(1 - ease(k)) * Math.PI * 6;
      if (phase === "screws" && !busy && (k < 1 || i === lines.length - 1)) busy = { l, out, turn };
      for (const s of solids) if (s.part === l.id) {
        const g = groups.current.get(s.name);
        if (!g) continue;
        g.matrix.makeTranslation(l.mid.clone().addScaledVector(l.axis, out))
          .multiply(new THREE.Matrix4().makeRotationAxis(l.axis, turn)).multiply(new THREE.Matrix4().makeTranslation(l.mid.clone().negate()));
        g.matrixWorldNeedsUpdate = true;
      }
    });
    // the hex key on the screw that is going in, drawn as wide as that screw's socket
    const b = busy as { l: ScrewLine; out: number; turn: number } | null, mesh = key.current;
    if (mesh) {
      mesh.visible = !!b && !still && b.l.row.reach !== "blocked" && t < 1;
      if (b) {
        const long = 70, r = b.l.row.key_mm / Math.sqrt(3);
        mesh.scale.set(r, long, r);
        mesh.position.copy(b.l.top).addScaledVector(b.l.axis, b.out + long / 2 - 1);
        mesh.quaternion.setFromAxisAngle(b.l.axis, b.turn).multiply(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.l.axis));
      }
    }
  }, [fresh, lines, m4, phase, solids, step, still, way]);

  // ---- the lines the parts or the screws go in along
  const rails = useMemo(() => {
    const p: THREE.Vector3[] = [];
    if (step && way && phase === "parts" && step.way !== "none") {
      for (const id of step.parts) {
        const box = solids.filter((s) => s.part === id).reduce((b, s) => b.union(s.box), new THREE.Box3()), c = box.getCenter(new THREE.Vector3());
        for (let i = 0; i < 24; i++) p.push(c.clone().applyMatrix4(way(i / 24)), c.clone().applyMatrix4(way((i + 0.55) / 24)));
      }
    }
    if (phase === "screws") for (const l of lines) p.push(l.top, l.top.clone().addScaledVector(l.axis, l.row.travel_mm));
    return new THREE.BufferGeometry().setFromPoints(p.length ? p : [new THREE.Vector3(), new THREE.Vector3()]);
  }, [step, way, phase, lines, solids]);
  useEffect(() => () => rails.dispose(), [rails]);

  // ---- time: the camera goes first, then the parts. Only frames that change something are drawn (a phone's battery)
  const clock = useRef({ t: 0, look: 1, over: true, from: FROM.clone(), target: new THREE.Vector3(), dist: 0 });
  const aim = useCallback((k: number) => {
    if (!controls) return;
    const half = THREE.MathUtils.degToRad(camera.fov / 2);
    const dist = shot.radius / Math.sin(Math.min(half, Math.atan(Math.tan(half) * (size.width / Math.max(size.height, 1)))));
    const c = clock.current;
    if (!c.dist) k = 1;
    const q = new THREE.Quaternion().setFromUnitVectors(c.from, shot.from), dir = c.from.clone().applyQuaternion(new THREE.Quaternion().slerp(q, k));
    const target = c.target.clone().lerp(shot.target, k), d = THREE.MathUtils.lerp(c.dist || dist, dist, k);
    camera.position.copy(target).addScaledVector(dir.normalize(), d);
    camera.near = Math.max(dist / 500, 0.1); camera.far = dist * 40; camera.updateProjectionMatrix();
    controls.target.copy(target); controls.update();
  }, [camera, controls, shot, size.width, size.height]);

  useEffect(() => {
    if (!controls) return;
    const c = clock.current;
    const now = camera.position.clone().sub(controls.target);
    if (c.dist) { c.dist = now.length(); c.from = now.normalize(); c.target = controls.target.clone(); }
    c.t = 0; c.look = 0; c.over = false;
    last.current = shot.from.clone();
    if (still) { aim(1); c.look = 1; c.dist = camera.position.distanceTo(controls.target); }
    // a step that was left half way leaves nothing behind: everything stands in its place, then this step's parts move out
    groups.current.forEach((g) => { g.matrix.identity(); g.matrixWorldNeedsUpdate = true; });
    pose(phase === "done" ? 1 : 0);
    invalidate();
    // a drag takes the camera from here: it is not pulled back
    const taken = () => { c.look = 1; };
    controls.addEventListener("start", taken);
    return () => controls.removeEventListener("start", taken);
    // a new size re-aims below; it does not start the step again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [controls, step, phase, run, still]);
  useEffect(() => {
    if (clock.current.look >= 1 && controls) { aim(1); invalidate(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [size.width, size.height]);

  useFrame((_, dt) => {
    const c = clock.current;
    if (still || !controls || (c.over && c.look >= 1)) return;
    const d = Math.min(dt, 0.05);
    if (c.look < 1) {
      c.look = c.dist ? Math.min(1, c.look + d / LOOK_S) : 1;
      aim(ease(c.look));
      if (c.look >= 1) c.dist = camera.position.distanceTo(controls.target);
    }
    if (!c.over && c.look >= 0.75) {
      c.t = length ? Math.min(1, c.t + d / length) : 1;
      pose(phase === "screws" ? c.t : ease(c.t));
      if (c.t >= 1) { c.over = true; onEnd(phase); }
    }
    invalidate();
  });

  return (
    <>
      <PerspectiveCamera makeDefault fov={32} position={[150, -190, 120]}>
        {/* a lamp beside the camera: some steps are looked at from below */}
        <directionalLight position={[0.5, 0.8, 1]} intensity={1.5} />
      </PerspectiveCamera>
      <OrbitControls makeDefault enableDamping={false} rotateSpeed={0.8} enablePan={false} />
      <ambientLight intensity={0.5} />
      <directionalLight position={[80, -120, 200]} intensity={0.9} />
      <Environment resolution={128} frames={1}>
        <Lightformer intensity={2} position={[0, 0, 10]} scale={[10, 10, 1]} />
        <Lightformer intensity={1} position={[10, -5, 2]} rotation={[0, Math.PI / 2, 0]} scale={[20, 2, 1]} />
        <Lightformer intensity={0.8} color="#ffd7b5" position={[0, 0, -10]} rotation={[Math.PI, 0, 0]} scale={[10, 10, 1]} />
      </Environment>
      {solids.map((s) => {
        const screwing = lines.some((l) => l.id === s.part);
        const shown = there.has(s.part) || (screwing && phase !== "parts");
        const on = phase === "parts" ? fresh.has(s.part) : phase === "screws" && screwing;
        return (
          <group key={s.name} visible={shown} matrixAutoUpdate={false} userData={{ part: s.part, on }}
            ref={(g) => { if (g) groups.current.set(s.name, g); else groups.current.delete(s.name); }}>
            <mesh geometry={s.geometry} name={s.name}>
              {/* a part with a colour of its own keeps it, and glows while it goes on */}
              <meshStandardMaterial color={on && !s.painted ? ACCENT : s.color} emissive={on && s.painted ? ACCENT : "#000000"} emissiveIntensity={0.22} metalness={s.bought && !on ? 0.5 : 0.05} roughness={s.bought ? 0.45 : 0.7} envMapIntensity={0.55}
                polygonOffset polygonOffsetFactor={1} polygonOffsetUnits={1} />
            </mesh>
            <lineSegments geometry={s.edges}><lineBasicMaterial color={on && !s.painted ? "#3a1605" : "#141312"} transparent opacity={0.55} /></lineSegments>
          </group>
        );
      })}
      <mesh ref={key} visible={false}><cylinderGeometry args={[1, 1, 1, 6]} /><meshStandardMaterial color="#c9ccd1" metalness={0.7} roughness={0.35} /></mesh>
      <lineSegments ref={rail} geometry={rails}><lineBasicMaterial color="#f5a077" transparent opacity={0.75} /></lineSegments>
    </>
  );
}

/** The 3D picture of one step. It is a picture for the eye: the words beside it say the same. */
export default function GuideView(props: Props & { label: string }) {
  const [drawn, setDrawn] = useState(false);
  return (
    <div className="relative h-full w-full">
      <div role="img" aria-label={props.label} className="view-canvas h-full w-full">
        <Canvas frameloop="demand" dpr={[1, 2]} gl={{ antialias: true, preserveDrawingBuffer: true }} className="cursor-grab active:cursor-grabbing"
          onCreated={({ gl, scene, invalidate }) => {
            gl.setClearColor("#161513"); gl.toneMapping = THREE.ACESFilmicToneMapping;
            // the browser tests read what is drawn, and where, from here (e2e/guide.spec.ts)
            (gl.domElement as HTMLCanvasElement & { __forgeScene?: THREE.Scene }).__forgeScene = scene;
            invalidate(); requestAnimationFrame(() => invalidate());
          }}>
          <Scene {...props} />
          <DrawnSignal onDrawn={() => setDrawn(true)} />
        </Canvas>
      </div>
      {!drawn && <ViewNote />}
    </div>
  );
}
