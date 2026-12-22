"use client";
// A small picture of every row of the parts list, drawn once from the same solids as the 3D view: what to look for on the table.
import { useEffect, useState } from "react";
import * as THREE from "three";
import { decodeF32, decodeU32 } from "@/lib/api";
import { isScrew } from "@/lib/guide";
import type { SysBuild } from "@/lib/systems";

const SIZE = 224;

/** The direction a screw's points spread the most: its axis, pointing at its head. */
function screwAxis(p: Float32Array): { mid: THREE.Vector3; axis: THREE.Vector3; length: number } {
  const n = p.length / 3, mid = new THREE.Vector3();
  for (let i = 0; i < n; i++) mid.add(new THREE.Vector3(p[3 * i], p[3 * i + 1], p[3 * i + 2]));
  mid.divideScalar(n);
  let axis = new THREE.Vector3(0.6, 0.5, 0.62);
  const v = new THREE.Vector3();
  for (let k = 0; k < 24; k++) {
    const next = new THREE.Vector3();
    for (let i = 0; i < n; i++) { v.set(p[3 * i], p[3 * i + 1], p[3 * i + 2]).sub(mid); next.addScaledVector(v, v.dot(axis)); }
    axis = next.normalize();
  }
  let lo = Infinity, hi = -Infinity, wide = 0, at = 0;
  for (let i = 0; i < n; i++) {
    v.set(p[3 * i], p[3 * i + 1], p[3 * i + 2]).sub(mid);
    const t = v.dot(axis), r = Math.sqrt(Math.max(0, v.lengthSq() - t * t));
    lo = Math.min(lo, t); hi = Math.max(hi, t);
    if (r > wide + 1e-3) { wide = r; at = t; }
  }
  if (at < (lo + hi) / 2) axis.negate();
  return { mid: mid.addScaledVector(axis, (at < (lo + hi) / 2 ? -1 : 1) * (lo + hi) / 2), axis, length: hi - lo };
}

/** {part id: a data URL}. Empty without WebGL: the names and sizes still stand. */
export function usePartPictures(build: SysBuild): Record<string, string> {
  const [made, setMade] = useState<{ of: SysBuild; pictures: Record<string, string> } | null>(null);
  useEffect(() => {
    let live = true, gl: THREE.WebGLRenderer | null = null;
    const out: Record<string, string> = {};
    const work = async () => {
      gl = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
      gl.setSize(SIZE, SIZE, false);
      gl.toneMapping = THREE.ACESFilmicToneMapping;
      const solids = (id: string) => build.components.filter((c) => c.part === id);
      const longest = Math.max(...build.parts.filter((p) => isScrew(p.id)).flatMap((p) => solids(p.id)).map((c) => screwAxis(decodeF32(c.mesh.positions)).length), 1);
      for (const row of build.bom) {
        await new Promise((r) => setTimeout(r));      // one picture at a time: the page stays quick
        if (!live) return;
        const scene = new THREE.Scene(), used: { dispose: () => void }[] = [];
        const box = new THREE.Box3(), boxes: THREE.Box3[] = [];
        for (const c of solids(row.ids[0])) {
          const g = new THREE.BufferGeometry();
          g.setAttribute("position", new THREE.BufferAttribute(decodeF32(c.mesh.positions), 3));
          g.setIndex(new THREE.BufferAttribute(decodeU32(c.mesh.indices), 1));
          g.computeVertexNormals();
          const m = new THREE.MeshStandardMaterial({ color: c.color, roughness: 0.6, metalness: 0.05, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
          const e = new THREE.BufferGeometry();
          e.setAttribute("position", new THREE.BufferAttribute(decodeF32(c.mesh.edges), 3));
          const l = new THREE.LineBasicMaterial({ color: "#141312", transparent: true, opacity: 0.6 });
          scene.add(new THREE.Mesh(g, m), new THREE.LineSegments(e, l));
          used.push(g, m, e, l);
          g.computeBoundingBox(); box.union(g.boundingBox!); boxes.push(g.boundingBox!.clone());
        }
        if (box.isEmpty()) continue;
        const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 4000);
        let from: THREE.Vector3, mid: THREE.Vector3, half: number, up = new THREE.Vector3(0, 0, 1);
        if (isScrew(row.ids[0])) {                      // lying on its side, every screw to the same scale
          const s = screwAxis(decodeF32(solids(row.ids[0])[0].mesh.positions));
          const side = Math.abs(s.axis.z) < 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(0, 1, 0);
          up = new THREE.Vector3().crossVectors(s.axis, side).normalize();
          from = new THREE.Vector3().crossVectors(up, s.axis).normalize().negate().addScaledVector(s.axis, 0.35).normalize();
          mid = s.mid; half = longest * 0.56;
        } else {
          from = new THREE.Vector3(1, -1.25, 0.9);
          // a motor is known by its shaft: looked at from the side where its smallest solid is
          const by = [...boxes].sort((a, b) => b.getSize(new THREE.Vector3()).length() - a.getSize(new THREE.Vector3()).length());
          if (by.length > 1) {
            const off = by[by.length - 1].getCenter(new THREE.Vector3()).sub(by[0].getCenter(new THREE.Vector3())), far = by[0].getSize(new THREE.Vector3()).length();
            for (const k of ["x", "y", "z"] as const) if (Math.abs(off[k]) > 0.1 * far) from[k] = Math.abs(from[k]) * Math.sign(off[k]);
          }
          from.normalize(); mid = box.getCenter(new THREE.Vector3());
          half = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1);
        }
        cam.up.copy(up); cam.position.copy(mid).addScaledVector(from, 1000); cam.lookAt(mid);
        cam.updateMatrixWorld();
        if (!isScrew(row.ids[0])) {                     // as large as its outline allows
          half = 0;
          for (let i = 0; i < 8; i++) {
            const v = new THREE.Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).applyMatrix4(cam.matrixWorldInverse);
            half = Math.max(half, Math.abs(v.x), Math.abs(v.y));
          }
          half *= 1.06;
        }
        cam.left = cam.bottom = -half; cam.right = cam.top = half; cam.updateProjectionMatrix();
        const key = new THREE.DirectionalLight("#ffffff", 2.6), fill = new THREE.DirectionalLight("#ffe2cc", 0.9);
        key.position.copy(from).addScaledVector(up, 1.1); fill.position.copy(from).addScaledVector(up, -0.8);
        scene.add(key, fill, new THREE.AmbientLight("#ffffff", 0.9));
        gl.render(scene, cam);
        const url = gl.domElement.toDataURL("image/png");
        for (const id of row.ids) out[id] = url;
        used.forEach((u) => u.dispose());
        setMade({ of: build, pictures: { ...out } });
      }
    };
    work().catch(() => undefined).finally(() => { gl?.dispose(); gl?.forceContextLoss(); });
    return () => { live = false; };
  }, [build]);
  return made?.of === build ? made.pictures : {};
}
