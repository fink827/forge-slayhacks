"use client";
import ViewGizmo from "@/components/ViewGizmo";
import DrawnSignal from "@/components/DrawnSignal";
import ViewNote from "@/components/ViewNote";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Grid, OrbitControls, PerspectiveCamera } from "@react-three/drei";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { decodeF32, decodeU32 } from "@/lib/api";
import type { SysBuild, SysRunMotion } from "@/lib/systems";
import type { RunClock } from "@/lib/runClock";
import type { PlayClock } from "@/lib/playClock";
import PlayDriver from "./PlayDriver";
import FloorPath from "./FloorPath";
import { lampRoom, MOVES } from "@/lib/stage";
import LitParts, { type Lit } from "./say/LitParts";
import Snapshot from "./Snapshot";
import type { Shot } from "@/lib/poster";

// CAD convention: Z is up.
THREE.Object3D.DEFAULT_UP.set(0, 0, 1);

const ACCENT = MOVES;

interface Props {
  build: SysBuild; selected: string | null; hovered: string | null; explode: number; pose: number; fitNonce: number;
  /** Parts a check or a refused change names: drawn like the selection, the rest dimmed. */
  focus?: string[] | null;
  /** The machine running (or paused part-way): the view follows this clock. */
  run?: RunClock | null;
  /** The preview of the machine's program ("Drive it", "Play it"): the view follows it, the body of a base moves. */
  play?: PlayClock | null;
  /** While it runs: draw what stands still see-through, so that what turns behind it shows. */
  seeInside?: boolean;
  /** Parts that have just changed: they light up for a moment. */
  lit?: Lit | null;
  /** A dialog covers the page: the view draws only what changes, so that the dialog has the computer to itself. */
  resting?: boolean;
  /** Filled with a way to get a clean drawing of the view ("Save a picture"). */
  shot?: React.RefObject<Shot | null>;
  onSelect: (part: string | null) => void; onHover: (part: string | null) => void;
}

function useGeometries(build: SysBuild) {
  const geos = useMemo(() => build.components.map((c) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(decodeF32(c.mesh.positions), 3));
    g.setIndex(new THREE.BufferAttribute(decodeU32(c.mesh.indices), 1));
    g.computeVertexNormals();
    const e = new THREE.BufferGeometry();
    e.setAttribute("position", new THREE.BufferAttribute(decodeF32(c.mesh.edges), 3));
    return { name: c.name, part: c.part, color: c.color, painted: !!c.painted, purchased: c.kind === "purchased", geometry: g, edges: e };
  }), [build]);
  useEffect(() => () => geos.forEach((g) => { g.geometry.dispose(); g.edges.dispose(); }), [geos]);
  return geos;
}

const STILL = new THREE.Matrix4();

/** Per solid that moves, its rigid motion at `value` of the build's motion: a turn about the line the
 *  server's checks turned the same solid about. Solids that are not in a group stay where they are. */
function usePose(build: SysBuild, value: number) {
  return useMemo(() => {
    const out = new Map<string, THREE.Matrix4>();
    const m = build.motion;
    if (!m || m.kind !== "turn" || value === 0) return out;
    for (const g of m.groups) {
      const o = new THREE.Vector3(...g.origin);
      const t = new THREE.Matrix4().makeTranslation(o.x, o.y, o.z)
        .multiply(new THREE.Matrix4().makeRotationAxis(new THREE.Vector3(...g.axis).normalize(), THREE.MathUtils.degToRad(value * g.per_unit)))
        .multiply(new THREE.Matrix4().makeTranslation(-o.x, -o.y, -o.z));
      for (const name of g.components) out.set(name, t);
    }
    return out;
  }, [build, value]);
}

/** Draws the machine where the clock is: every frame it writes the turn of each moving solid, and how far the ground has gone
 *  by, straight into the scene. No mesh is rebuilt and React renders nothing. When it goes, all is as it was built. */
function RunDriver({ build, clock, explode, solids, ground, block }: {
  build: SysBuild; clock: RunClock; explode: number; solids: React.RefObject<Map<string, THREE.Group>>;
  ground: React.RefObject<THREE.Object3D | null>; block: React.RefObject<THREE.Group | null>;
}) {
  const m = clock.motion;
  const moves = useMemo(() => {
    const off = new Map(build.explode.map((e) => [e.component, new THREE.Vector3(...e.direction).multiplyScalar(e.distance)]));
    const partOf = new Map(build.components.map((c) => [c.name, c.part]));
    return m.groups.flatMap((g) => {
      const origin = new THREE.Vector3(...g.origin), axis = new THREE.Vector3(...g.axis).normalize();
      const lead = off.get(g.components.find((n) => partOf.get(n) === g.part) ?? "") ?? new THREE.Vector3();
      return g.components.map((name) => {
        // in the exploded view a screw keeps its place beside the part it turns with, so it goes round with it;
        // a gripper's solids are shifted as the "Open" slider shifts them
        const apart = m.kind === "turn" && (partOf.get(name) ?? "").startsWith("screw_") ? (off.get(name) ?? new THREE.Vector3()).clone().sub(lead) : null;
        return { name, origin, axis, per: THREE.MathUtils.degToRad(g.per_unit), apart };
      });
    });
  }, [build, m]);
  const turn = useMemo(() => ({ m: new THREE.Matrix4(), r: new THREE.Matrix4(), v: new THREE.Vector3() }), []);
  useEffect(() => {
    const drawn = solids.current, plane = ground.current;
    const at = plane?.position.clone();
    return () => {
      for (const { name } of moves) drawn?.get(name)?.matrix.copy(STILL);
      if (plane && at) plane.position.copy(at);
    };
  }, [moves, solids, ground]);
  const section = gridCell(build) * 10;
  const home = build.bbox.min[2] - 0.01;
  useFrame((_, dt) => {
    clock.tick(Math.min(dt, 0.1));   // a frame that came late moves on by a tenth of a second at most, it does not jump
    const { m: t, r, v } = turn;
    for (const s of moves) {
      const g = solids.current?.get(s.name);
      if (!g) continue;
      r.makeRotationAxis(s.axis, (clock.value * s.per) % (2 * Math.PI));
      v.copy(s.origin).applyMatrix4(r);
      t.copy(r).setPosition(s.origin.x - v.x, s.origin.y - v.y, s.origin.z - v.z);
      if (s.apart) {                                  // R (p + apart) − apart, so that the shift turns with it
        v.copy(s.apart).multiplyScalar(explode);
        const { x, y, z } = v;
        v.applyMatrix4(r);
        t.elements[12] += v.x - x; t.elements[13] += v.y - y; t.elements[14] += v.z - z;
      }
      g.matrix.copy(t);
    }
    if (m.ground && ground.current) {
      const d = clock.value * m.ground.mm_per_unit, [x, y] = m.ground.direction;
      ground.current.position.set((d * x) % section, (d * y) % section, home);
    }
    if (block.current) block.current.visible = explode === 0 && clock.value >= (m.close ?? 0) - 1e-6;
  });
  return null;
}

/** The object of the gripper's duty: a see-through block of its width, where the fingers meet it. */
function HeldObject({ object, ref }: { object: Pick<NonNullable<SysRunMotion["object"]>, "center" | "axes" | "size">; ref: React.Ref<THREE.Group> }) {
  const [matrix, box, edges] = useMemo(() => {
    const [u, v, w] = object.axes.map((a) => new THREE.Vector3(...a));
    const b = new THREE.BoxGeometry(...object.size);
    return [new THREE.Matrix4().makeBasis(u, v, w).setPosition(...object.center), b, new THREE.EdgesGeometry(b)];
  }, [object]);
  useEffect(() => () => { box.dispose(); edges.dispose(); }, [box, edges]);
  return (
    <group ref={ref} visible={false} matrixAutoUpdate={false} matrix={matrix} name="held-object">
      <mesh geometry={box} raycast={() => null}>
        <meshStandardMaterial color="#c8c4bd" transparent opacity={0.4} roughness={0.6} depthWrite={false} />
      </mesh>
      <lineSegments geometry={edges} raycast={() => null}><lineBasicMaterial color="#dedad4" transparent opacity={0.7} /></lineSegments>
    </group>
  );
}

/** Where a base that drives stood when its program began: the outline of its footprint, left on the ground. */
function StartMark({ build }: { build: SysBuild }) {
  const [w, d] = build.bbox.size, [x0, y0, z0] = build.bbox.min;
  const edges = useMemo(() => { const flat = new THREE.PlaneGeometry(w, d), e = new THREE.EdgesGeometry(flat); flat.dispose(); return e; }, [w, d]);
  useEffect(() => () => edges.dispose(), [edges]);
  return (
    <lineSegments geometry={edges} position={[x0 + w / 2, y0 + d / 2, z0 + 0.05]} raycast={() => null}>
      <lineBasicMaterial color="#c8c4bd" transparent opacity={0.55} />
    </lineSegments>
  );
}

const gridCell = (build: SysBuild) => {
  const span = Math.max(build.bbox.size[0], build.bbox.size[1], 20);
  return span > 300 ? 10 : span > 60 ? 5 : 1;
};

/** The default direction the camera looks from: front-left and above, from −y. */
const FROM = new THREE.Vector3(1, -1.25, 0.8);

/** Where to look from when the system first appears. A system with a motion (the gripper's fingers) is seen
 *  from the side where its moving solids reach the edge of the machine, so what moves is in front, not
 *  behind the parts that stand still. Each horizontal axis is turned only when the moving solids clearly
 *  reach one side more than the other (by over 5 % of the machine's size); otherwise the default stays. */
export function viewFrom(build: SysBuild, boxOf: (name: string) => THREE.Box3 | null): THREE.Vector3 {
  const from = FROM.clone();
  const m = build.motion;
  if (!m) return from;
  const moving = new THREE.Box3();
  for (const g of m.groups) for (const name of g.components) { const b = boxOf(name); if (b) moving.union(b); }
  if (moving.isEmpty()) return from;
  const { min, max, size } = build.bbox;
  for (const [axis, k] of [["x", 0], ["y", 1]] as const) {
    const gapPlus = max[k] - moving.max[axis], gapMinus = moving.min[axis] - min[k];
    if (Math.abs(gapPlus - gapMinus) <= 0.05 * size[k]) continue;
    from[axis] = Math.abs(from[axis]) * (gapPlus < gapMinus ? 1 : -1);
  }
  return from;
}

/** A view this narrow is a phone's: the machine is framed by its own bounds (below), not by the sphere round it. */
export const PHONE_VIEW_PX = 520;

/** How far from `centre`, looking along `towards` (the direction from the centre to the camera), a camera with this vertical angle
 *  and aspect must stand for every corner of `box` to land inside the view, less `room` (the share of the view's half width and
 *  half height the machine may use: the buttons and the strips drawn over the view are outside it). */
export function distanceToFit(box: THREE.Box3, centre: THREE.Vector3, towards: THREE.Vector3, fov: number, aspect: number, room: { x: number; y: number }) {
  const back = towards.clone().normalize();
  const right = new THREE.Vector3().crossVectors(new THREE.Vector3(0, 0, 1), back).normalize();
  const up = new THREE.Vector3().crossVectors(back, right).normalize();
  const tanY = Math.tan(THREE.MathUtils.degToRad(fov / 2)), tanX = tanY * aspect;
  const q = new THREE.Vector3();
  let dist = 0;
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
    q.set(x, y, z).sub(centre);
    const ahead = q.dot(back);       // a corner nearer the camera than the centre needs the camera further back
    dist = Math.max(dist, ahead + Math.abs(q.dot(right)) / (tanX * room.x), ahead + Math.abs(q.dot(up)) / (tanY * room.y));
  }
  return dist;
}

/** Frames the system when it first appears and when asked (fitNonce); an edit keeps the view.
 *  `drawn` is the box round the solids where they are drawn: turned and exploded.
 *  On a phone the view takes its size late (the panels settle, the tour's strip opens): while the camera still stands where the
 *  framing put it, a new size frames the machine again, so it is never left cut off at an edge. */
function CameraRig({ drawn, fitNonce, from, across }: { drawn: () => THREE.Box3; fitNonce: number; from: THREE.Vector3; across: number }) {
  const { camera, controls, size } = useThree() as unknown as {
    camera: THREE.PerspectiveCamera; controls: OrbitControlsImpl | null; size: { width: number; height: number } };
  const now = useRef({ drawn, from, size, across });
  useEffect(() => { now.current = { drawn, from, size, across }; });
  const seen = useRef(across);      // the machine's size when the view was last set for it
  const framed = useRef<THREE.Vector3 | null>(null);   // where the camera stood when the machine was last framed
  const frame = useCallback(() => {
    if (!controls) return;
    const { drawn, from, size } = now.current;
    const box = drawn();
    const c = box.getCenter(new THREE.Vector3());
    let dist: number;
    if (size.width <= PHONE_VIEW_PX) {
      // the buttons over the view's top and the strips over its bottom take about 52 px each; the sides keep a little air
      const room = { x: 1 - 28 / Math.max(size.width, 1), y: Math.max(1 - 104 / Math.max(size.height, 1), 0.4) };
      dist = distanceToFit(box, c, from, camera.fov, size.width / Math.max(size.height, 1), room);
    } else {
      const r = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1);
      // far enough that the bounding sphere fits the narrower of the view's two angles
      const half = THREE.MathUtils.degToRad(camera.fov / 2);
      dist = r / Math.sin(Math.min(half, Math.atan(Math.tan(half) * (size.width / Math.max(size.height, 1))))) * 0.94;
    }
    camera.up.set(0, 0, 1);
    camera.position.copy(c.clone().add(from.clone().normalize().multiplyScalar(dist)));
    camera.near = Math.max(dist / 1000, 0.01);
    camera.far = dist * 50;
    camera.lookAt(c);
    camera.updateProjectionMatrix();
    controls.target.copy(c);
    controls.update();
    framed.current = camera.position.clone();
    seen.current = now.current.across;
  }, [camera, controls]);
  // a machine that became much larger would run out of the view: step back from it, in the same direction
  useEffect(() => {
    const k = across / seen.current;
    if (!controls || !(k > 1.25)) return;
    camera.position.sub(controls.target).multiplyScalar(k).add(controls.target);
    camera.far *= k;
    camera.updateProjectionMatrix();
    controls.update();
    seen.current = across;
  }, [across, camera, controls]);
  // any other edit must not move the camera: only the first build and an explicit "fit" do
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { frame(); }, [controls, fitNonce]);
  useEffect(() => {
    const was = framed.current;
    if (size.width > PHONE_VIEW_PX || !was || camera.position.distanceTo(was) > 1e-3 * Math.max(camera.position.length(), 1)) return;
    frame();
  }, [size.width, size.height, camera, frame]);
  return null;
}

/** The front page's light, so that a machine looks the same here: a warm lamp that casts its shadow on the floor, and a rim light. */
function Lights({ build }: { build: SysBuild }) {
  const { gl, scene } = useThree();
  useEffect(() => {
    const t = lampRoom(gl);
    scene.environment = t;
    return () => { scene.environment = null; t.dispose(); };
  }, [gl, scene]);
  const lamp = useRef<THREE.DirectionalLight>(null);
  const { min, max } = build.bbox;
  const [centre, r] = useMemo(() => {
    const a = new THREE.Vector3(...min), b = new THREE.Vector3(...max);
    return [a.clone().add(b).multiplyScalar(0.5), Math.max(b.sub(a).length() / 2, 10)];
  }, [min, max]);
  useEffect(() => {
    const l = lamp.current;
    if (!l) return;
    l.target.position.copy(centre); l.target.updateMatrixWorld();
    const c = l.shadow.camera, w = r * 2.6;      // the exploded view reaches further out than the machine
    c.left = c.bottom = -w; c.right = c.top = w; c.near = 1; c.far = r * 10; c.updateProjectionMatrix();
    l.shadow.normalBias = r * 0.006;
  }, [centre, r]);
  return (
    <>
      <ambientLight intensity={0.4} />
      <directionalLight ref={lamp} color="#fff4ea" intensity={1.35} castShadow shadow-mapSize={[1024, 1024]} shadow-radius={5}
        position={[centre.x + 0.6 * 3 * r, centre.y - 0.85 * 3 * r, centre.z + 1.1 * 3 * r]} />
      <directionalLight color="#ffc9a3" intensity={0.9} position={[-120, 90, 40]} />
      <mesh position={[centre.x, centre.y, min[2] - 0.05]} receiveShadow raycast={() => null}>
        <planeGeometry args={[r * 14, r * 14]} /><shadowMaterial opacity={0.5} />
      </mesh>
    </>
  );
}

function Scene({ build, selected, hovered, explode, pose, fitNonce, focus, lit, run, play, seeInside, shot, onSelect, onHover }: Props) {
  const solids = useRef(new Map<string, THREE.Group>());
  const ground = useRef<THREE.Mesh>(null);
  const block = useRef<THREE.Group>(null);
  const body = useRef<THREE.Group>(null);
  const geos = useGeometries(build);
  const focused = useMemo(() => (focus?.length ? new Set(focus) : null), [focus]);
  const turned = usePose(build, pose);
  const offsets = useMemo(() => new Map(build.explode.map((e) => [e.component, e])), [build]);
  const span = Math.max(build.bbox.size[0], build.bbox.size[1], 20);
  const drawn = () => {
    const { min, max } = build.bbox;
    if (!explode && !pose) return new THREE.Box3(new THREE.Vector3(...min), new THREE.Vector3(...max));
    return geos.reduce((all, g) => {
      g.geometry.computeBoundingBox();
      const b = g.geometry.boundingBox!.clone().applyMatrix4(turned.get(g.name) ?? STILL), o = offsets.get(g.name);
      return all.union(o ? b.translate(new THREE.Vector3(...o.direction).multiplyScalar(o.distance * explode)) : b);
    }, new THREE.Box3());
  };
  const from = useMemo(() => viewFrom(build, (name) => {
    const g = geos.find((x) => x.name === name);
    if (!g) return null;
    g.geometry.computeBoundingBox();
    return g.geometry.boundingBox!.clone();
  }), [build, geos]);
  const cell = gridCell(build);
  const rolling = !!run?.motion.ground;
  // what hides the turning parts is drawn see-through. Gears that lie flat are hidden by the plates above them only, as on the
  // front page; about any other line, everything that stands still may be in the way
  const inTheWay = useMemo(() => {
    const motion = run?.motion ?? (play ? build.run?.motion : null);
    if (!motion || !seeInside) return null;
    const groups = motion.groups, turning = new Set(groups.flatMap((g) => g.components));
    const box = (g: (typeof geos)[number]) => { g.geometry.computeBoundingBox(); return g.geometry.boundingBox!; };
    const still = geos.filter((g) => !turning.has(g.name));
    if (!groups.every((g) => Math.abs(g.axis[2]) > 0.99)) return new Set(still.map((g) => g.name));
    const gears = new Set(groups.flatMap((g) => g.mesh ?? [])), wheels = geos.filter((g) => gears.has(g.name) || gears.has(g.part));
    const level = Math.min(...(wheels.length ? wheels : geos).map((g) => (box(g).min.z + box(g).max.z) / 2));
    const [w, d] = build.bbox.size;
    return new Set(still.filter((g) => { const { min, max } = box(g);
      return min.z > level && (max.x - min.x) * (max.y - min.y) > 0.25 * w * d; }).map((g) => g.name));
  }, [run, play, seeInside, geos, build]);
  // the made parts that move wear the accent, as on the front page. While something is picked or pointed out, that alone does:
  // the colour always says "look here"
  const picked = !!focused || !!selected;
  const moving = useMemo(() => new Set((build.run?.motion ?? build.motion)?.groups.flatMap((g) => g.components) ?? []), [build]);
  return (
    <>
      <PerspectiveCamera makeDefault fov={35} position={[150, -150, 120]} />
      <OrbitControls makeDefault enableDamping dampingFactor={0.12} rotateSpeed={0.8}
                     mouseButtons={{ LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN }} />
      <CameraRig drawn={drawn} fitNonce={fitNonce} from={from} across={Math.hypot(...build.bbox.size)} />
      <Lights build={build} />
      <group ref={body} name="preview-body" matrixAutoUpdate={false}>
      <group onPointerMissed={() => onSelect(null)}>
        {geos.map((g) => {
          const o = offsets.get(g.name);
          const k = o ? o.distance * explode : 0;
          const on = focused?.has(g.part) ?? false, dim = focused ? !on : !!inTheWay?.has(g.name);
          // while a check's parts are shown, only they are drawn in the selection colour
          const sel = focused ? on : g.part === selected, hov = g.part === hovered && !sel;
          // a part with a colour of its own keeps it: selected it glows, and moving it is not turned orange
          const orange = !g.painted && (sel || !picked && !g.purchased && moving.has(g.name)), glow = g.painted && sel;
          return (
            <group key={g.name} position={o ? [o.direction[0] * k, o.direction[1] * k, o.direction[2] * k] : [0, 0, 0]}>
              {/* the turn first, about the solid's true axis; the exploded-view shift (above) moves the turned solid */}
              <group matrixAutoUpdate={false} matrix={turned.get(g.name) ?? STILL}
                ref={(o) => { if (o) solids.current.set(g.name, o); else solids.current.delete(g.name); }}>
              <mesh geometry={g.geometry} name={g.name} castShadow={!dim}
                userData={{ focus: on, dim, base: { color: !g.painted && !g.purchased && moving.has(g.name) ? ACCENT : g.color, opacity: inTheWay?.has(g.name) ? 0.2 : 1 } }} receiveShadow={!dim}
                onClick={(e) => { e.stopPropagation(); onSelect(g.part); }}
                onPointerOver={(e) => { e.stopPropagation(); onHover(g.part); }}
                onPointerOut={() => onHover(null)}>
                {/* keyed: three compiles a material opaque or see-through, so dimming needs a new one */}
                <meshStandardMaterial key={dim ? "dim" : "solid"} color={orange ? ACCENT : g.color} metalness={g.purchased ? 0.6 : 0.05}
                  roughness={g.purchased ? 0.4 : 0.62} envMapIntensity={orange ? 0.42 : 0.7}
                  emissive={hov || glow ? ACCENT : "#000000"} emissiveIntensity={glow ? 0.32 : hov ? 0.18 : 0}
                  transparent={dim} opacity={dim ? 0.2 : 1} depthWrite={!dim}
                  polygonOffset polygonOffsetFactor={1} polygonOffsetUnits={1} />
              </mesh>
              <lineSegments geometry={g.edges} raycast={() => null}>
                <lineBasicMaterial color={sel ? "#3a1605" : "#141312"} transparent opacity={dim ? 0.2 : 0.55} />
              </lineSegments>
              </group>
            </group>
          );
        })}
      </group>
      </group>
      {play && <PlayDriver build={build} clock={play} solids={solids} body={body} block={block} />}
      {play?.play.ground && <StartMark build={build} />}
      {!!play?.play.ground?.track_mm && <FloorPath play={play.play} floor={build.bbox.min[2]} body={body} />}
      {play?.play.object && <HeldObject object={play.play.object} ref={block} />}
      {run && <RunDriver build={build} clock={run} explode={explode} solids={solids} ground={ground} block={block} />}
      {run?.motion.object && <HeldObject object={run.motion.object} ref={block} />}
      {/* while the base drives, the fine lines would flicker past: only the wide ones are drawn */}
      <Grid ref={ground} position={[0, 0, build.bbox.min[2] - 0.01]} rotation={[Math.PI / 2, 0, 0]} args={[10, 10]}
            cellSize={cell} sectionSize={cell * 10} cellThickness={rolling ? 0 : 0.6} sectionThickness={1.1}
            cellColor="#34322e" sectionColor={rolling ? "#6b665e" : "#57534c"} fadeDistance={span * (play?.play.ground ? 20 : 8)} fadeStrength={1.5}
            infiniteGrid followCamera={false} />
      {!play && <ViewGizmo above={132} />}
      {lit && <LitParts lit={lit} />}
      {shot && <Snapshot shot={shot} />}
    </>
  );
}

/** The browser tests read where the camera stands from here too (e2e/judge-1214.spec.ts). */
function ExposeCamera() {
  const { camera, gl } = useThree();
  useEffect(() => { (gl.domElement as HTMLCanvasElement & { __forgeCamera?: THREE.Camera }).__forgeCamera = camera; }, [camera, gl]);
  return null;
}

export default function SystemViewport(props: Props) {
  const [drawn, setDrawn] = useState(false);
  return (
    <div className="relative h-full w-full">
    <div role="img" className="h-full w-full"
      aria-label="3D view of the machine. Drag to turn it, scroll or pinch to zoom, click a part to select it. The parts, their dimensions and the checks are in the panels beside it.">
    <Canvas frameloop={props.resting && drawn ? "demand" : "always"} shadows dpr={[1, 2]} gl={{ antialias: true, preserveDrawingBuffer: true }}
      className={props.hovered ? "cursor-pointer" : "cursor-grab active:cursor-grabbing"}
      onCreated={({ gl, scene }) => {
        gl.setClearColor("#161513"); gl.toneMapping = THREE.NeutralToneMapping; gl.toneMappingExposure = 0.8;
        gl.shadowMap.type = THREE.PCFSoftShadowMap;
        // the browser tests read where each solid is drawn from here (e2e/systems.spec.ts)
        (gl.domElement as HTMLCanvasElement & { __forgeScene?: THREE.Scene }).__forgeScene = scene;
      }}>
      <ExposeCamera />
      <Scene {...props} />
      <DrawnSignal onDrawn={() => setDrawn(true)} />
    </Canvas>
    </div>
    {!drawn && <ViewNote />}
    </div>
  );
}
