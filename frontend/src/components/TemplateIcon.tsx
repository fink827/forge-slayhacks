import { Aperture, Bolt, Box, Boxes, DoorOpen, FoldVertical, Hexagon, Paperclip, Infinity as InfinityIcon, CircleDot, Cog, Combine, Cpu, Disc3, Link2, PanelTop, CornerDownRight, type LucideProps } from "lucide-react";

const MAP: Record<string, React.ComponentType<LucideProps>> = {
  wheel: Disc3, bracket: CornerDownRight, enclosure: Cpu, spur_gear: Cog, shaft_coupler: Link2,
  mounting_plate: PanelTop, gear_pair: Combine, timing_pulley: Aperture, bearing_housing: CircleDot, threaded_fastener: Bolt, belt_drive: InfinityIcon, motor_mount: Boxes, sheet_metal_bracket: FoldVertical, snap_fit: Paperclip, hinge: DoorOpen, standoff: Hexagon, custom: Box,
};

export function TemplateIcon({ id, ...p }: { id: string } & LucideProps) {
  const I = MAP[id] || Box;
  return <I {...p} />;
}
