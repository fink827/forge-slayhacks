"use client";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { reducedMotion } from "@/lib/store/util";
import type { SysBuild } from "@/lib/systems";

/** The parts a change reached, and how strongly each is lit: what was asked for (1), what followed (less). */
export interface Lit { build: SysBuild; parts: Map<string, number>; /** Still being built: a faint light that stays. */ planned?: boolean }

const SECONDS = 4;   // up at once, a good two seconds at full strength, then out
const GLOW = new THREE.Color("#f0692d");

/** Lights the changed parts for a moment, then lets them go out. With reduced motion they stay evenly lit, and go out at once.
 *  It writes the light straight into the solids' materials: no mesh is rebuilt and React renders nothing. */
export default function LitParts({ lit }: { lit: Lit }) {
  const { scene } = useThree();
  const t = useRef(0);
  const partOf = useMemo(() => new Map(lit.build.components.map((c) => [c.name, c.part])), [lit]);
  const still = useMemo(() => reducedMotion(), []);
  // each material's own colour, and what was last written over it: a colour that is neither was set by the view since (the part was
  // selected), and is its own from then on
  const own = useRef(new Map<THREE.MeshStandardMaterial, { is: THREE.Color; lit: THREE.Color }>());
  /** The part takes on the accent's colour and glows a little: light alone only bleaches a pale part. */
  const light = (m: THREE.MeshStandardMaterial, level: number) => {
    let c = own.current.get(m);
    if (!c || !m.color.equals(c.lit)) own.current.set(m, c = { is: m.color.clone(), lit: new THREE.Color() });
    m.color.copy(c.lit.copy(c.is).lerp(GLOW, Math.min(level, 1) * 0.8));
    m.emissive.copy(GLOW); m.emissiveIntensity = level * 0.35;
  };
  const each = (fn: (m: THREE.MeshStandardMaterial, strength: number) => void) => scene.traverse((o) => {
    const strength = o instanceof THREE.Mesh ? lit.parts.get(partOf.get(o.name) ?? "") : undefined;
    const m = strength ? (o as THREE.Mesh).material : null;
    if (m instanceof THREE.MeshStandardMaterial) fn(m, strength!);
  });
  useEffect(() => {
    t.current = 0;
    const was = own.current;
    return () => { was.forEach((c, m) => { if (m.color.equals(c.lit)) m.color.copy(c.is); m.emissive.set("#000000"); m.emissiveIntensity = 0; }); was.clear(); };
  }, [lit, scene]);
  useFrame((_, dt) => {
    if (t.current > SECONDS && !lit.planned) return;
    t.current += Math.min(dt, 0.1);
    if (lit.planned) {
      const level = still ? 0.4 : 0.35 + 0.15 * Math.sin(t.current * 2.4);
      each((m, strength) => light(m, level * strength));
      return;
    }
    const x = Math.min(t.current / SECONDS, 1);
    const level = x >= 1 ? 0 : still ? 0.6 : Math.min(x * 14, 1, (1 - x) * 2.4) * (0.85 + 0.15 * Math.cos(x * 8 * Math.PI));
    each((m, strength) => light(m, level * strength));
  });
  return null;
}
