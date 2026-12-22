"use client";
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";

/** Inside a canvas: says once that it has drawn. The second frame, so the model is in it and the camera is placed.
 *  (Not in ViewNote.tsx: that one is in the page's first bundle, which must not carry the 3D code.) */
export default function DrawnSignal({ onDrawn }: { onDrawn: () => void }) {
  const frames = useRef(0);
  useFrame(() => { if (++frames.current === 2) onDrawn(); });
  return null;
}
