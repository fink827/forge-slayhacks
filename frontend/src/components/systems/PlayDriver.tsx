"use client";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import type { PlayClock } from "@/lib/playClock";
import type { SysBuild } from "@/lib/systems";

const STILL = new THREE.Matrix4();

/** Where the body of a base on wheels is: turned about its middle, then moved. */
function place(out: THREE.Matrix4, pivot: THREE.Vector3, up: THREE.Vector3, heading: number, at: [number, number, number]) {
  const p = pivot.clone().applyMatrix4(out.makeRotationAxis(up, heading));
  return out.setPosition(pivot.x - p.x + at[0], pivot.y - p.y + at[1], pivot.z - p.z + at[2]);
}

/** Draws the machine where the preview of its program is: every frame it writes each turning solid and, for a base on
 *  wheels, the body over the ground, straight into the scene. When it goes, the solids and the camera are as they were. */
export default function PlayDriver({ build, clock, solids, body, block }: {
  build: SysBuild; clock: PlayClock;
  solids: React.RefObject<Map<string, THREE.Group>>; body: React.RefObject<THREE.Group | null>; block: React.RefObject<THREE.Group | null>;
}) {
  const { groups, ground } = clock.play;
  const moves = useMemo(() => groups.flatMap((g) => {
    const origin = new THREE.Vector3(...g.origin), axis = new THREE.Vector3(...g.axis).normalize();
    return g.components.map((name) => ({ name, origin, axis, motor: g.motor, per: THREE.MathUtils.degToRad(g.per_step) }));
  }), [groups]);
  const rolls = useMemo(() => ground && { pivot: new THREE.Vector3(...ground.pivot), up: new THREE.Vector3(...ground.up).normalize() }, [ground]);
  const turn = useMemo(() => ({ m: new THREE.Matrix4(), r: new THREE.Matrix4(), v: new THREE.Vector3() }), []);

  useEffect(() => {
    const drawn = solids.current, whole = body.current, held = block.current;
    if (held) held.visible = true;
    return () => {
      for (const { name } of moves) drawn?.get(name)?.matrix.copy(STILL);
      whole?.matrix.copy(STILL);
      if (held) held.visible = false;
    };
  }, [moves, solids, body, block]);

  // a base that drives: stand far enough back to see the whole of its way, and afterwards where the visitor stood
  const { camera, controls, size } = useThree() as unknown as {
    camera: THREE.PerspectiveCamera; controls: OrbitControlsImpl | null; size: { width: number; height: number } };
  const stood = useRef<{ from: THREE.Vector3; target: THREE.Vector3; near: number; far: number } | null>(null);
  useEffect(() => {
    if (!controls || !rolls) return;
    const was = { from: camera.position.clone(), target: controls.target.clone(), near: camera.near, far: camera.far };
    stood.current = was;
    const [x0, y0, z0] = build.bbox.min, [x1, y1, z1] = build.bbox.max;
    const all = new THREE.Box3(), m = new THREE.Matrix4(), at = clock.t;
    for (const move of clock.play.moves) {
      for (const k of [0, 0.5, 1]) {
        clock.t = move.at + move.s * k;
        const { body: b } = clock.now();
        place(m, rolls.pivot, rolls.up, b.heading, b.at);
        for (const x of [x0, x1]) for (const y of [y0, y1]) for (const z of [z0, z1]) all.expandByPoint(new THREE.Vector3(x, y, z).applyMatrix4(m));
      }
    }
    clock.t = at;
    const c = all.getCenter(new THREE.Vector3()), r = Math.max(all.getSize(new THREE.Vector3()).length() / 2, 1);
    const half = THREE.MathUtils.degToRad(camera.fov / 2);
    // a base that can be pointed about is given some floor round it, and is seen from high enough to point at it
    const room = ground!.track_mm ? Math.max(r, 1.6 * Math.max(x1 - x0, y1 - y0)) : r;
    const dist = (room / Math.sin(Math.min(half, Math.atan(Math.tan(half) * (size.width / Math.max(size.height, 1)))))) * 0.9;
    const from = was.from.clone().sub(was.target).normalize();
    if (ground!.track_mm && from.z < 0.62) from.set(from.x, from.y, 0).setLength(Math.sqrt(1 - 0.62 * 0.62)).setZ(0.62);
    camera.position.copy(c).addScaledVector(from, dist);
    // nearer than this and, from this far off, the floor's grid could no longer be told from the shadow plane under it
    camera.near = Math.max(dist / 100, 0.01);
    camera.far = dist * 50;
    camera.updateProjectionMatrix();
    controls.target.copy(c);
    controls.update();
    return () => {
      camera.position.copy(was.from); camera.near = was.near; camera.far = was.far; camera.updateProjectionMatrix();
      controls.target.copy(was.target); controls.update();
    };
  // framed once, when the preview opens: a new path, or a window that changes size, keeps the view the visitor turned it to
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [controls, !!rolls]);

  useFrame((_, dt) => {
    clock.tick(Math.min(dt, 0.1));
    const now = clock.now();
    const { m: t, r, v } = turn;
    for (const s of moves) {
      const g = solids.current?.get(s.name);
      if (!g) continue;
      r.makeRotationAxis(s.axis, (now.net[s.motor] * s.per) % (2 * Math.PI));
      v.copy(s.origin).applyMatrix4(r);
      g.matrix.copy(t.copy(r).setPosition(s.origin.x - v.x, s.origin.y - v.y, s.origin.z - v.z));
    }
    if (rolls && body.current) place(body.current.matrix, rolls.pivot, rolls.up, now.body.heading, now.body.at);
  });
  return null;
}
