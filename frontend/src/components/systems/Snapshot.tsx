"use client";
import { useThree } from "@react-three/fiber";
import { useEffect } from "react";
import * as THREE from "three";
import type { Shot } from "@/lib/poster";

/** How a solid looks with nothing picked or pointed at (SystemViewport.tsx writes it on each mesh). */
export interface Base { color: string; opacity: number }

/** Lives inside the machine's view and hands out a clean drawing of it: seen from where the visitor has turned it to, with the
 *  whole machine in the frame (taken apart and part-way through a run as it is on screen), and with no part picked out. */
export default function Snapshot({ shot }: { shot: React.RefObject<Shot | null> }) {
  const get = useThree((s) => s.get);
  useEffect(() => {
    shot.current = (width, height) => {
      const { gl, scene, camera, controls } = get();
      const live = camera as THREE.PerspectiveCamera;
      const target = (controls as unknown as { target: THREE.Vector3 } | null)?.target ?? new THREE.Vector3();
      const meshes: THREE.Mesh[] = [];
      scene.traverse((o) => { if ((o as THREE.Mesh).isMesh && o.userData.base) meshes.push(o as THREE.Mesh); });
      if (!meshes.length) return null;

      // every corner of every solid, where it is drawn now
      scene.updateMatrixWorld();
      const eye = live.position.clone().sub(target).normalize();
      const right = new THREE.Vector3().crossVectors(live.up, eye).normalize(), up = new THREE.Vector3().crossVectors(eye, right);
      const xyz: number[] = [], v = new THREE.Vector3();
      for (const m of meshes) {
        const p = m.geometry.getAttribute("position");
        for (let i = 0; i < p.count; i++) {
          v.fromBufferAttribute(p, i).applyMatrix4(m.matrixWorld);
          xyz.push(v.dot(right), v.dot(up), v.dot(eye));
        }
      }
      const span = (k: number) => { let lo = Infinity, hi = -Infinity; for (let i = k; i < xyz.length; i += 3) { lo = Math.min(lo, xyz[i]); hi = Math.max(hi, xyz[i]); } return [lo, hi]; };
      const mid = [0, 1, 2].map((k) => { const [lo, hi] = span(k); return (lo + hi) / 2; });
      const centre = right.clone().multiplyScalar(mid[0]).addScaledVector(up, mid[1]).addScaledVector(eye, mid[2]);
      const tan = Math.tan(THREE.MathUtils.degToRad(live.fov / 2)), aspect = width / height;
      let far = 1;
      for (let i = 0; i < xyz.length; i += 3) {
        const near = xyz[i + 2] - mid[2];   // how far this corner stands towards the eye
        far = Math.max(far, near + Math.abs(xyz[i] - mid[0]) / (tan * aspect), near + Math.abs(xyz[i + 1] - mid[1]) / tan);
      }
      const view = new THREE.PerspectiveCamera(live.fov, aspect, Math.max(far / 1000, 0.01), far * 50);
      view.up.copy(live.up);
      view.position.copy(centre).addScaledVector(eye, far * 1.08);
      view.lookAt(centre);
      view.updateMatrixWorld();
      // seen in perspective, what is near looks bigger than what is far: move and scale the drawing until the machine is in
      // the middle of it and fills it
      const seen = new THREE.Box2(), dot = new THREE.Vector2();
      for (let i = 0; i < xyz.length; i += 3) {
        v.set(0, 0, 0).addScaledVector(right, xyz[i]).addScaledVector(up, xyz[i + 1]).addScaledVector(eye, xyz[i + 2]).project(view);
        seen.expandByPoint(dot.set(v.x, v.y));
      }
      const at = seen.getCenter(new THREE.Vector2()), across = seen.getSize(new THREE.Vector2());
      const zoom = Math.min(1.84 / across.x, 1.84 / across.y);
      view.setViewOffset(width, height, (at.x + 1 - 1 / zoom) * width / 2, (1 - at.y - 1 / zoom) * height / 2, width / zoom, height / zoom);

      // nothing picked, pointed at or dimmed for a check: each solid in its own colour, and afterwards as it was
      const back = meshes.map((m) => {
        const mat = m.material as THREE.MeshStandardMaterial, base = m.userData.base as Base;
        const was = { color: mat.color.clone(), emissive: mat.emissive.clone(), opacity: mat.opacity, transparent: mat.transparent, depthWrite: mat.depthWrite, shadow: m.castShadow };
        mat.color.set(base.color); mat.emissive.set("#000000");
        mat.opacity = base.opacity; mat.transparent = base.opacity < 1; mat.depthWrite = base.opacity >= 1; m.castShadow = base.opacity >= 1;
        mat.needsUpdate = true;
        return () => { mat.color.copy(was.color); mat.emissive.copy(was.emissive); mat.opacity = was.opacity; mat.transparent = was.transparent; mat.depthWrite = was.depthWrite; m.castShadow = was.shadow; mat.needsUpdate = true; };
      });
      const ratio = gl.getPixelRatio(), size = gl.getSize(new THREE.Vector2());
      const out = document.createElement("canvas");
      out.width = width; out.height = height;
      try {
        gl.setPixelRatio(1); gl.setSize(width, height, false);
        gl.render(scene, view);
        out.getContext("2d")!.drawImage(gl.domElement, 0, 0, width, height);
      } finally {
        back.forEach((restore) => restore());
        gl.setPixelRatio(ratio); gl.setSize(size.x, size.y, false);
        gl.render(scene, live);
      }
      return out;
    };
    return () => { shot.current = null; };
  }, [get, shot]);
  return null;
}
