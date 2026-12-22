"use client";
import { Html, Line } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import * as THREE from "three";
import type { DrivePlay } from "@/lib/drive";
import { floorTapped } from "@/lib/floor";

/** The floor a base drives on: a tap on it (not a drag that turns the view, not a tap on the machine) is reported as mm
 *  ahead and left of where the base began, and the path pointed out so far is drawn with its points numbered. */
export default function FloorPath({ play, floor, body }: { play: DrivePlay; floor: number; body: React.RefObject<THREE.Group | null> }) {
  const { camera, gl } = useThree();
  const ground = play.ground!;
  const frame = useMemo(() => {
    const up = new THREE.Vector3(...ground.up).normalize(), ahead = new THREE.Vector3(...ground.ahead).normalize();
    const left = new THREE.Vector3().crossVectors(up, ahead);
    const start = new THREE.Vector3(...ground.pivot);
    start.addScaledVector(up, floor - start.dot(up));                                  // under the middle of its wheels
    return { up, ahead, left, start };
  }, [ground, floor]);

  useEffect(() => {
    const el = gl.domElement;
    let down: { id: number; x: number; y: number; at: number } | null = null;
    const ray = new THREE.Raycaster(), at = new THREE.Vector3(), plane = new THREE.Plane();
    const press = (e: PointerEvent) => {
      // a second finger is a pinch, not a tap
      down = !down && e.isPrimary && e.button === 0 ? { id: e.pointerId, x: e.clientX, y: e.clientY, at: e.timeStamp } : null;
    };
    const move = (e: PointerEvent) => {
      if (down && e.pointerId === down.id && Math.hypot(e.clientX - down.x, e.clientY - down.y) > (e.pointerType === "touch" ? 10 : 5)) down = null;
    };
    const lift = (e: PointerEvent) => {
      const was = down;
      down = null;
      if (!was || e.pointerId !== was.id || e.timeStamp - was.at > 700) return;
      const box = el.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - box.left) / box.width) * 2 - 1, 1 - ((e.clientY - box.top) / box.height) * 2), camera);
      if (body.current && ray.intersectObject(body.current, true).some((hit) => (hit.object as THREE.Mesh).isMesh)) { floorTapped(null); return; }
      plane.setFromNormalAndCoplanarPoint(frame.up, frame.start);
      if (!ray.ray.intersectPlane(plane, at)) return;
      at.sub(frame.start);
      floorTapped({ ahead: Math.round(at.dot(frame.ahead)), left: Math.round(at.dot(frame.left)) });
    };
    const drop = () => { down = null; };
    el.addEventListener("pointerdown", press);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", lift);
    el.addEventListener("pointercancel", drop);
    return () => {
      el.removeEventListener("pointerdown", press);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", lift);
      el.removeEventListener("pointercancel", drop);
    };
  }, [camera, gl, frame, body]);

  const points = useMemo(() => (play.path ?? []).map((p) =>
    frame.start.clone().addScaledVector(frame.ahead, p.ahead).addScaledVector(frame.left, p.left).addScaledVector(frame.up, 0.4)), [play.path, frame]);
  if (!points.length) return null;
  return (
    <group name="floor-path">
      <Line points={[frame.start.clone().addScaledVector(frame.up, 0.4), ...points]} color="#f26b2a" lineWidth={2} raycast={() => null} />
      {points.map((p, i) => {
        // legs that only turn stay where they are: one badge says all of their numbers
        if (i + 1 < points.length && points[i + 1].distanceTo(p) < 8) return null;
        let first = i;
        while (first > 0 && points[first - 1].distanceTo(p) < 8) first--;
        return (
          <Html key={i} position={p} center zIndexRange={[5, 0]} style={{ pointerEvents: "none" }}>
            <span aria-hidden data-testid="path-point" className="grid h-5 min-w-5 place-items-center rounded-full bg-raised px-1 text-[11px] font-semibold tabular-nums text-slate-50 ring-1 ring-accent">
              {first === i ? i + 1 : `${first + 1}–${i + 1}`}</span>
          </Html>
        );
      })}
    </group>
  );
}
