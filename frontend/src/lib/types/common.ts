import type { Requirements } from "./requirements";
// Core design, project and build types shared by every area of the app (shared file: small PRs only).
export type ParamKind = "float" | "int" | "bool" | "enum";
export type ParamValue = number | boolean | string;

export interface ParamDef {
  name: string; label: string; kind: ParamKind; default: ParamValue;
  min: number | null; max: number | null; unit: string; group: string;
  description: string; options: string[];
}
export interface Spec {
  spec_version: number; template: string; name: string; material: string; units: string;
  params: Record<string, ParamValue>; features: Record<string, unknown>[];
}
export interface TemplateDef {
  id: string; name: string; description: string; category: string; default_material: string;
  example_prompt: string; params: ParamDef[]; default_spec: Spec;
}
export interface Material {
  id: string; name: string; density: number; process: string; tensile_mpa: number; color: string;
  max_temp_c: number; note: string;
}
export interface FaceInfo {
  id: number; type: string; area: number; center: number[]; radius?: number; axis?: number[]; normal?: number[];
  /** feature-tree node that created this face (from build-history attribution) */
  feature?: string;
}
export interface MeshData {
  positions: string; indices: string; edges: string; vertex_count: number; triangle_count: number;
  face_ranges: [number, number][]; faces: FaceInfo[];
}
export interface BuildComponent { name: string; material: string; color: string; mesh: MeshData }
export interface Check {
  id: string; title: string; status: "pass" | "warn" | "fail" | "info"; detail: string; formula: string;
  kind: "geometric" | "estimate" | "rule";
  /** One plain sentence from the check's own values (the server writes it); absent when it has none. */
  plain?: string;
}
export interface ComponentAnalysis {
  name: string; material: string; material_name: string; density: number; volume_mm3: number;
  area_mm2: number; mass_g: number; bbox: { min: number[]; max: number[]; size: number[] };
  center_of_mass: number[]; faces: number; edges: number; mesh_volume_error_pct: number; quantity: number;
  /** bought, not made */
  purchased?: boolean;
  /** a mounting envelope (a motor, say): no mass is reported */
  reference?: boolean;
}
/** One assembly constraint, measured on the built solids. */
export interface AssemblyMate {
  kind: "coaxial" | "fit" | "contact" | "clearance"; a: string; b: string; title: string; ok: boolean; detail?: string;
  expected: Record<string, number> | null; measured: Record<string, number> | null;
}
/** Two parts that overlap, with the overlapping solid as a mesh. */
export interface AssemblyClash {
  a: string; b: string; volume_mm3: number; center: number[]; bbox: { min: number[]; max: number[] };
  mesh: { positions: string; indices: string; count: number };
}
export interface AssemblyReport { pairs_checked: number; clashes: AssemblyClash[]; mates: AssemblyMate[] }
/** The blank a sheet-metal part is cut from, before bending. */
export interface FlatPattern {
  length: number; width: number; bend_x: number; /** every bend line, the first being bend_x */ bend_xs?: number[]; holes: [number, number][]; bend_zone: [number, number];
  bend_allowance: number; bend_deduction: number; outside_setback: number; angle_deg: number;
  inside_radius: number; k_factor: number; thickness: number; cut_length: number; hole_diameter: number; note: string;
}
export interface Orientation {
  orientation: string; up: number[]; overhang_area: number; contact_area: number; height: number;
  score: number; stable: boolean;
}
export interface Analysis {
  units: string; material: Material;
  components: ComponentAnalysis[];
  totals: { volume_mm3: number; mass_g: number; area_mm2: number; bbox_size: number[]; bbox: { min: number[]; max: number[] } };
  wall_thickness: { min: number; p05: number; median: number; samples: number; thin_points: number[][] } | null;
  min_cylinder_diameter: number | null;
  orientations: Orientation[];
  fdm: { assumptions: string; formula: string; used_volume_mm3: number; filament_length_m: number; filament_mass_g: number } | null;
  cnc: { assumptions: string; formula: string; stock_volume_mm3: number; removal_pct: number; stock_mass_g: number } | null;
  checks: Check[];
  derived: Record<string, string>;
}
export interface FeatureNode { name: string; type: string; detail: string; params: string[]; enabled: boolean }
export interface BomRow {
  item: number; part: string; qty: number; material: string; volume_cm3: number | ""; mass_g: number | "";
  size_mm: string; process: string;
}
export interface Build {
  bom?: BomRow[];
  spec: Spec; spec_hash: string; components: BuildComponent[]; analysis: Analysis;
  feature_tree: FeatureNode[]; timing_ms: Record<string, number>;
  kinematics?: { component: string; origin: number[]; axis: number[]; ratio: number }[];
  /** exploded view: how far each component moves, and which way, at full explosion */
  explode?: { component: string; direction: number[]; distance: number }[];
  assembly?: AssemblyReport | null;
  flat_pattern?: FlatPattern | null;
  /** fixes for the warnings and failures (design review) */
  review?: import("./agent").Review | null;
  /** an everyday object's own sizes (backend forge/everyday.py): what the Params panel lists for it instead of the Custom Part's */
  recipe?: { id: string; name: string; params: ParamDef[]; values: Record<string, number>; /** things to say next that fit it */ try?: string[]; /** where the first view looks from, when its front is not at the usual corner */ view?: [number, number, number] | null } | null;
}
export interface Version {
  id: string; project_id: string; parent_id: string | null; number: number; spec: Spec;
  summary: { volume_mm3: number; mass_g: number; bbox_size: number[]; material: string; template: string } | null;
  message: string; source: string; created_at: number;
}
export interface Change { param: string; label: string; from: ParamValue | null; to: ParamValue; unit?: string }
export interface RefusalHelp {
  reason: string; makes: string; question: string; hint: string;
  jobs: { id: string; label: string; parts: { label: string; prompt: string }[] }[]; part_types: string[];
  /** every part type, with a request that builds one no check fails (absent on older messages) */
  catalogue?: { id: string; label: string; prompt: string }[];
}
export interface Message {
  id: string; role: "user" | "assistant" | "system"; content: string; version_id: string | null;
  meta: {
    engine?: string; model?: string | null; action?: string; assumptions?: string[]; warnings?: string[];
    errors?: string[]; changes?: Change[]; attempts?: number; key_source?: "user" | "server" | null;
    /** which AI provider read the request (absent on older messages: Claude) */
    provider?: string | null; provider_label?: string | null;
    load_n?: number; target_sf?: number; max_deflection_mm?: number;
    /** a design-review fix: every check before → after */
    review?: import("./agent").FixOutcome;
    /** the offline parser matched no part: what FORGE makes, a question, and parts that build (backend/forge/refusals.py) */
    help?: RefusalHelp;
  } | null;
  created_at: number;
  pending?: boolean;
}
export interface Project {
  id: string; name: string; created_at: number; updated_at: number; head_version_id: string | null;
  versions: Version[]; messages: Message[];
  /** what the part must do (absent on older servers) */
  requirements?: Requirements | null; requirements_text?: string | null;
}
export interface ProjectSummary {
  id: string; name: string; updated_at: number; head_version_id: string | null; template: string | null;
  summary: Version["summary"]; versions: number;
}
/** An AI provider a visitor may use with their own key (never an address: the server keeps those). */
export interface LlmProvider {
  id: string; label: string; model: string; key_hint: string; keys_url: string; free_tier: string; key_optional: boolean;
}
export interface Health {
  status: string; cad: string; db?: string; kernel: string; cadquery: string; fea?: boolean; generative?: boolean;
  llm: { configured: boolean; byok: boolean; model: string | null; mode: "llm" | "byok" | "rules";
         /** providers this server accepts a visitor's key for (absent on older servers) */
         providers?: LlmProvider[]; server_provider?: string | null; server_model?: string | null }; templates: number;
  /** this server's limits and measured times (a slow host states its own; absent on older servers) */
  host?: { cad_timeout_s: number; generative_resolutions: ("draft" | "fast" | "high")[];
           generative_times: Partial<Record<"draft" | "fast" | "high", string>>; times_measured_on: string | null;
           demo_minutes: number | null };
}
export interface SavedComponent { id: string; name: string; spec: Spec; summary: Version["summary"]; created_at: number }
export interface Views {
  [k: string]: { label: string; visible: [number, number][][]; hidden: [number, number][][]; bounds: number[]; note?: string };
}

