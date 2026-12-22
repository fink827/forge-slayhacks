// Generative design (topology optimisation) types: the request, the live stream and the result.
import type { FeaLoad, FeaResult } from "./fea";
import type { Spec } from "./common";

export type GenResolution = "draft" | "fast" | "high";
export type GenDomain = "part" | "bbox";
export type GenPhase = "voxelise" | "optimise" | "reconstruct" | "verify";
/** Print direction for the overhang rule: the design must print along it without supports. */
export type GenPrintDir = "+x" | "-x" | "+y" | "-y" | "+z" | "-z";

export interface GenRequest {
  spec: Spec; component?: string; fixtures: number[]; loads: FeaLoad[];
  target_fraction?: number; target_mass_g?: number; min_member_mm: number;
  resolution: GenResolution; domain: GenDomain; verify_quality?: "coarse" | "normal" | "fine";
  overhang?: GenPrintDir;
  /** mirror symmetry about the part's x, y or z mid-plane: only half is optimised */
  symmetry?: "x" | "y" | "z";
  /** further loads the part must also carry, one at a time, on the first load's faces */
  extra_cases?: { force_n: number; direction: FeaLoad["direction"] }[];
  /** limit stress: the safety factor (99th-percentile von Mises) the optimiser should aim for */
  target_sf?: number;
}

/** A triangle mesh as base64 buffers (float32 positions, uint32 indices). */
export interface GenMesh { positions: string; indices: string; vertex_count: number; triangle_count: number }

export interface GenProblem {
  shape: number[]; voxel_mm: number; origin: number[]; voxels: number; part_voxels: number; volume_error_pct: number;
  volume_fraction: number; target_mass_g: number; original_mass_g: number; keep_fraction: number;
  filter_radius_mm: number; fixed_nodes: number; load_cases: number; holes: number; notes: string[]; domain: GenDomain;
  symmetry?: "x" | "y" | "z" | null; solved_voxels?: number;
}
export interface GenIter {
  i: number; compliance: number; volume_fraction: number; change: number; beta: number; seconds: number;
  /** voxels whose density changed by more than the tolerance in this iteration */
  moving?: number;
  /** only while the stress limit is active: the optimiser's own 99th-percentile stress, MPa */
  stress?: number;
}
/** "Limit stress": what was aimed for, what the optimiser's voxel model reached, what the independent check found. */
export interface GenStressLimit {
  target_sf: number; limit_mpa: number; strength_mpa: number; optimiser_mpa: number; optimiser_sf: number;
  optimiser_met: boolean; verified_sf: number; reached: boolean; method: "p2-tet" | "voxel";
  from_iteration: number | null; quantile: number; p: number;
}

export interface GenChecks {
  watertight: boolean; oriented: boolean; shells: number; volume_mm3: number; positive_volume: boolean;
  voxel_volume_mm3: number; volume_error_pct: number; volume_ok: boolean; inside_domain: boolean;
  min_wall_mm: number | null; wall_p05_mm: number | null; wall_median_mm: number | null;
  exact_holes: number; exact_boundary: "part" | "box" | "none"; ok: boolean;
  // part domain only: how far the mesh reaches outside the original part (exact signed distance)
  outside_part_mm?: number | null; outside_part_before_mm?: number | null; moved_onto_part?: number | null;
  // places where the surface cuts through itself (0 = nowhere; measured on the delivered mesh), how many the
  // smoothing had made, and the vertices left unsmoothed to undo them
  self_intersections?: number; self_intersections_before?: number; unsmoothed_vertices?: number;
  // every triangle measured: walls of the design under `limit_mm` (area, thinnest), the original part's own
  // (`own_*`), and how many samples of the field the thin-sheet repair set to solid before meshing
  thin_walls?: { limit_mm: number; surface_mm2: number; area_mm2: number; min_mm: number | null; triangles: number;
                 own_area_mm2: number; own_min_mm: number | null; edge_area_mm2: number } | null;
  sheet_samples?: number; sheet_vertices_unsmoothed?: number; level_guard?: number;
}
export interface GenReport {
  islands: { count: number; volume_mm3: number; largest_mm3: number; with_support: number; with_load: number };
  cavities: { count: number; filled_mm3: number };
  holes: { total: number; kept: number; lost: number[] };
  voxel_volume_mm3: number; optimised_volume_mm3: number;
}
export interface GenStressResults {
  volume_mm3: number; mass_g: number; max_von_mises_mpa: number; p99_von_mises_mpa: number;
  max_displacement_mm: number; safety_factor: number; safety_factor_p99: number;
  equilibrium_error?: number; reaction_n?: number[]; applied_n?: number[];
}
export interface GenVerification {
  /** "p2-tet": FORGE's separate quadratic-tetrahedron FEA. "voxel": the optimiser's own element type (weaker evidence). */
  method: "p2-tet" | "voxel"; label: string;
  mesh: { vertices?: number; elements: number; dofs: number; element: string; size_mm: number };
  results: GenStressResults;
  surface?: FeaResult["surface"];
  material?: FeaResult["material"];
  notes: string[];
  /** the original part under the same supports and load; `quality`: the FEA mesh its figures come from (the chat's strength answer uses the fine one) */
  original: Omit<GenStressResults, "equilibrium_error" | "reaction_n" | "applied_n"> & { quality?: "coarse" | "normal" | "fine" | null };
  comparison: { mass_saved_pct: number; stiffness_ratio: number | null; deflection_ratio: number | null; stress_ratio_p99: number | null };
  mapping?: { load_area_ratio: number | null; fixed_area_ratio: number | null;
              fixed_faces?: { face: number; area_mm2: number; area_original_mm2: number; ratio: number }[] };
  /** report-only reading of the stresses: target met?, share of the surface above strength, where the peak is */
  stress_check?: { target_sf: number; safety_factor_p99: number; ok: boolean; strength_mpa: number; peak_over_strength: number | null;
                   hotspot: { position: [number, number, number]; von_mises_mpa: number } | null; surface_over_strength_pct: number | null };
  timing_ms?: { mesh: number; solve: number; total: number };
  /** the one verdict on the check (fea.verdict): the governing factor, lowest of any case, and what it means */
  verdict?: { safety_factor: number; text: string };
  /** with several load cases: every case's numbers; the fields above are the worst case's */
  worst_case?: number;
  cases?: { case: number; results: GenStressResults; original: GenVerification["original"]; comparison: GenVerification["comparison"] }[];
}
export interface GenResult {
  job: string; problem: GenProblem; component: string;
  material: { id: string; name: string; density: number };
  optimisation: { iterations: number; converged: boolean; compliance: number; volume_fraction: number; gray_level: number;
                  history: GenIter[]; elements: number; dofs: number; solver: string; beta: number; change: number;
                  /** how still the design was over the last iterations; `settled` is reported for a run that ended at its cap */
                  settle?: { window: number; voxels: number; tol: number; compliance_change: number | null; moving: number | null;
                             moving_share: number | null; settled: boolean } };
  prediction: { max_displacement_mm: number[]; compliance_nmm: number[] };
  mesh: GenMesh; bbox: { min: number[]; max: number[] };
  checks: GenChecks; report: GenReport;
  mass: { original_g: number; target_g: number; generated_g: number; saved_pct: number };
  verification: GenVerification;
  /** present when a print direction was set: how well the result obeys the overhang rule */
  overhang: null | { direction: GenPrintDir; solid_voxels: number; unsupported_voxels: number; unsupported_kept_voxels: number;
                     overhang_area_mm2: number; surface_area_mm2: number; plate_contact_mm2: number; limit_deg: number };
  /** null unless "Limit stress" was on */
  stress_limit: GenStressLimit | null;
  limits: string[]; notes: string[]; timing_s: Record<string, number>;
}

export type GenEvent =
  | { type: "phase"; phase: GenPhase }
  | ({ type: "voxelise" } & GenProblem)
  | { type: "start"; elements: number; dofs: number; max_iter: number; solver: string }
  | ({ type: "iter" } & GenIter)
  | ({ type: "shape"; i: number; final: boolean } & GenMesh)
  | { type: "reconstruct"; checks: GenChecks; report: GenReport; triangles: number }
  | { type: "verify"; method: string }
  | { type: "result"; data: GenResult }
  | { type: "error"; message: string; errors: string[] };
