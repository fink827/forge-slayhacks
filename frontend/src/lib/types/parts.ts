// Part-library, manufacturing and assembly types. Add new types here, not in common.ts.
import type { Spec } from "./common";

/** A read-only link to one version of a project. */
export interface ShareLink { token: string; version: number | null; created_at: number }
export interface SharedDesign { name: string; version: number; spec: Spec; shared_at: number; has_requirements?: boolean }

/** What FORGE recognised in an imported STEP part, and the plate it designed for it. */
export interface ImportHole { diameter: number; axis: number[]; depth: number; center: number[]; open?: boolean[]; through?: boolean }
export interface ImportPattern {
  holes: number[]; count: number; diameter: number; kind: "pair" | "square" | "rectangle" | "circle" | "group";
  description: string; normal: number[]; through: boolean; depth: number;
}
export interface ImportAdapter {
  spec: Spec; pattern: number; screw: string | null; hole_diameter: number;
  plate: { length: number; width: number; thickness: number }; openings: number; notes: string[];
  checks: { overlap_mm3: number; unverified: number; touching: boolean; gap_mm: number; holes_checked: number;
            worst_axis_offset_mm: number; ok: boolean };
}
export interface StepImportResult {
  file: { name: string; solids: number; volumes_mm3: number[] };
  part: { bbox: { min: number[]; max: number[]; size: number[] }; volume_mm3: number; faces: number;
          holes: ImportHole[]; bosses: ImportHole[];
          /** ring-shaped recesses around a hub (not holes) */
          recesses?: ImportHole[]; patterns: ImportPattern[] };
  adapter: ImportAdapter | null; no_adapter_reason: string | null;
  /** the imported part as a mesh, in the plate's frame when there is a plate */
  reference: { positions: string; indices: string; count: number };
  notes: string[];
}

/** ISO 286 hole-basis fit: limits of hole and shaft and the clearance range (negative = interference). */
export interface FitLimits { code: string; lower_mm: number; upper_mm: number; min_mm: number; max_mm: number }
export interface FitResult {
  designation: string; code: string; size_mm: number; hole: FitLimits; shaft: FitLimits;
  min_clearance_mm: number; max_clearance_mm: number; kind: "clearance" | "transition" | "interference";
  use: string; printing_note: string;
}
