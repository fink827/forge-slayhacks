// Part-library, manufacturing and assembly state and actions. Add yours here, not in core.ts.
import type { StateCreator } from "zustand";
import { api } from "../api";
import type { StepImportResult } from "../types";
import type { ForgeState } from "./index";
import { addMessages, onScreen } from "./current";
import { errOf } from "./util";

/** An imported STEP part: what was recognised, the plate designed for it, and (once the plate
 *  is built) the part kept as a reference mesh for that project. Session-only: the plate is an
 *  ordinary saved design, the imported file is not stored. */
export interface ImportState {
  busy: boolean; error: string | null; result: StepImportResult | null;
  /** the file, kept so the plate can be re-designed with another pattern or thickness */
  file: { name: string; data_b64: string } | null;
  pattern: number; thickness: number;
  /** the screw size the user chose ("m4"), or "" for the one inferred from the holes */
  screw: string;
  /** the imported part drawn as a ghost behind this project's plate */
  reference: { projectId: string; name: string; mesh: StepImportResult["reference"] } | null;
  showReference: boolean;
}
export const IMPORT0: ImportState = { busy: false, error: null, result: null, file: null, pattern: 0, thickness: 5, screw: "",
                                      reference: null, showReference: true };

export interface PartsSlice {
  imp: ImportState;
  setImport: (p: Partial<ImportState>) => void;
  /** read a STEP file and recognise it; without a file, re-design with the current pattern, thickness and screw */
  importStep: (file?: File) => Promise<void>;
  /** create a project from the designed plate and keep the part as its reference */
  buildAdapter: () => Promise<void>;
}

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Imports answer in any order: only the latest one asked for is shown, with its own file. */
let importRun = 0;

export const createPartsSlice: StateCreator<ForgeState, [], [], PartsSlice> = (set, get) => ({
  imp: IMPORT0,
  setImport: (p) => set({ imp: { ...get().imp, ...p } }),
  importStep: async (file) => {
    const mine = ++importRun;
    let f = get().imp.file;
    try {
      if (file) {
        if (file.size > 12_000_000) throw new Error("The file is larger than 12 MB.");
        f = { name: file.name, data_b64: toBase64(await file.arrayBuffer()) };
      }
      if (mine !== importRun) return;
      if (!f) { set({ imp: { ...get().imp, busy: false } }); return; }
      const first = !!file;
      set({ imp: { ...get().imp, busy: true, error: null, file: f, ...(first ? { result: null, pattern: 0, screw: "" } : {}) } });
      const { pattern, thickness, screw } = get().imp;
      const result = await api.importStep({ filename: f.name, data_b64: f.data_b64,
                                            ...(first ? {} : { pattern, thickness, ...(screw ? { screw } : {}) }) });
      if (mine !== importRun) return;
      set({ imp: { ...get().imp, busy: false, file: f, result, thickness: result.adapter?.plate.thickness ?? get().imp.thickness } });
    } catch (e) {
      if (mine !== importRun) return;
      set({ imp: { ...get().imp, busy: false, error: errOf(e).message, ...(file ? { result: null } : {}) } });
    }
  },
  buildAdapter: async () => {
    const { result, file } = get().imp;
    if (!result?.adapter || !file) return;
    const a = result.adapter;
    const name = `Adapter plate for ${file.name.replace(/\.(step|stp)$/i, "")}`;
    const project = await get().startFromSpec({ ...a.spec, name }, name);
    if (!project) return;
    set({ imp: { ...get().imp, reference: { projectId: project.id, name: file.name, mesh: result.reference }, showReference: true } });
    const pat = result.part.patterns[a.pattern];
    const text = `Imported ${file.name}: ${result.part.holes.length} round hole${result.part.holes.length === 1 ? "" : "s"}, ` +
      `${pat.description}${pat.through ? " (through)" : ` (blind, ${pat.depth.toPrecision(3)} mm deep)`}. ` +
      `Designed a ${a.plate.length} × ${a.plate.width} × ${a.plate.thickness} mm plate to bolt onto that face. ` +
      a.notes.join(" ") +
      ` Measured against the imported solid: ${a.checks.overlap_mm3 === 0 ? "no overlap" : `${a.checks.overlap_mm3.toFixed(2)} mm³ of overlap`}, ` +
      `${a.checks.touching ? "seated on the face" : `${a.checks.gap_mm.toFixed(3)} mm off the face`}, ` +
      `all ${a.checks.holes_checked} holes in line (largest axis offset ${a.checks.worst_axis_offset_mm < 1e-6 ? "0.000" : a.checks.worst_axis_offset_mm.toFixed(4)} mm). ` +
      `The imported part is shown as a ghost for reference; it is not saved with the design.`;
    try {
      const n = await api.importNote(project.id, text);
      addMessages(set, get, n.project);
      if (onScreen(get, project.id)) set({ rightTab: "assistant" });
    } catch { /* the plate is built; the note is a convenience */ }
  },
});
