"use client";
import { useThree } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport } from "@react-three/drei";

/** The axis gizmo, in the bottom-right corner: the view buttons have the top right. On a view narrower than
 *  NARROW_VIEW_PX it sits closer to the edge, `clear` pixels up, above whatever bar is at the bottom; `above` raises it
 *  over a status chip of that many pixels (Systems), on a wide view too, where it also clears the button in the corner. */
export const NARROW_VIEW_PX = 640;
export default function ViewGizmo({ above, clear = 56 }: { above?: number; clear?: number } = {}) {
  const width = useThree((s) => s.size.width), narrow = width < NARROW_VIEW_PX;
  const height = useThree((s) => s.size.height);
  // kept inside a short view: its centre stays at least 48 px from either edge
  const lift = above == null ? 56 : Math.max(48, Math.min(above, height - 48));
  return (
    <GizmoHelper alignment="bottom-right"
      margin={narrow ? [48, above == null ? clear : lift] : [72, above == null ? 72 : width < 900 ? lift : 110]}>
      <GizmoViewport axisColors={["#ef4444", "#22c55e", "#3b82f6"]} labelColor="#161513" />
    </GizmoHelper>
  );
}
