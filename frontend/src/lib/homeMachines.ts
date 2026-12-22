// The three example machines on the front page. Their numbers are read from the build (backend/scripts/home_machines.py);
// here is only what they are called, how they are looked at and where they open.
import data from "@/data/home-machines.json";
import type { Look } from "./stage";

export type MachineId = "robot_chassis" | "gear_reduction" | "gripper";
type Row = (typeof data.machines)[number];
const row = (id: MachineId) => data.machines.find((m) => m.id === id) as Row;

export const MACHINES: { id: MachineId; name: string; tab: string; href: string; does: string; look: Look; n: Row }[] = [
  { id: "gear_reduction", name: "Gear reduction", tab: "Gears", href: "/systems?example=gear_reduction", does: "Turns motor speed into torque", n: row("gear_reduction"),
    look: { az: -58, el: 30, fill: 1.2, glass: ["front"], shown: 75 } },
  { id: "gripper", name: "Gripper", tab: "Gripper", href: "/systems?example=gripper", does: "Closes two fingers on an object", n: row("gripper"),
    look: { az: 62, el: 38, fill: 1.18, glass: ["front"] } },
  { id: "robot_chassis", name: "Robot base", tab: "Robot base", href: "/systems?example=robot_chassis", does: "Drives on two motors", n: row("robot_chassis"),
    look: { az: -52, el: 24, fill: 1.22 } },
];
export const LOOKS = Object.fromEntries(MACHINES.map((m) => [m.id, m.look])) as Record<MachineId, Look>;
