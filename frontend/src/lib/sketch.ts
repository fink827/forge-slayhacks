// Sketch to CAD: the picture is shrunk and stripped here, read by the visitor's own AI model through the
// FORGE server, and built only from the values the user confirmed. (backend/forge/routes/sketch.py)
import { ApiError, baseHeaders } from "./api";
import type { Build, Project } from "./types";

export interface SketchField { name: string; label: string; hint: string; type: "length" | "count" | "yesno"; min: number; max: number; optional: boolean; needs: string[] }
export interface SketchKind { id: string; label: string; plain: string; fields: SketchField[] }
export interface SketchAbout { kinds: SketchKind[]; providers: string[]; server: boolean }
export type SketchSource = "read" | "drawn" | "assumed" | "absent" | "missing";
export interface SketchValue { name: string; value: number | null; raw: number | null; own_unit: string | null; source: SketchSource; written: string }
export interface SketchProposal {
  kind: string | null; reason: string; unit: string; unit_assumed: boolean; fields: SketchValue[];
  unreadable: string[]; not_included: string[]; read_by: { provider: string; label: string; model: string };
  /** the date, when this is the kept answer of an earlier run and no model ran now */
  recorded?: string;
}

const MAX_SIDE = 1600;
const TYPES = /^image\/(jpeg|png|webp|heic|heif)$/;

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/sketch${path}`, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("Cannot reach the FORGE server. Check your connection and try again.");
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(body.error || (typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`), body.errors || [], res.status);
  return body as T;
}

export const sketchApi = {
  about: () => call<SketchAbout>(""),
  /** The example: its picture, and a real model's recorded answer to it. */
  example: async (): Promise<{ picture: Blob; proposal: SketchProposal }> => {
    const [proposal, pic] = await Promise.all([call<SketchProposal>("/example"), fetch("/sketch-example.jpg")]);
    if (!pic.ok) throw new ApiError("The example picture could not be loaded.");
    return { picture: await pic.blob(), proposal };
  },
  read: (picture: Blob, signal: AbortSignal) =>
    call<SketchProposal>("/read", { method: "POST", body: picture, signal, headers: { ...baseHeaders(true), "Content-Type": "image/jpeg" } }),
  build: (body: { kind: string; values: Record<string, number | null>; confirmed: string[]; corrected: number; read_by: string }) =>
    call<{ project: Project; build: Build }>("/build", { method: "POST", body: JSON.stringify(body), headers: { ...baseHeaders(), "Content-Type": "application/json" } }),
};

/** A new, smaller JPEG drawn from the picture's pixels, so the photo's metadata (place, time, phone) stays
 *  on this device. */
export async function shrink(file: File): Promise<Blob> {
  if (file.type && !TYPES.test(file.type)) throw new Error("Choose a photo or a scan (JPEG, PNG, WebP or HEIC).");
  if (file.size > 40_000_000) throw new Error("That picture is larger than 40 MB.");
  let bmp: ImageBitmap;
  try {
    bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    throw new Error("This browser can't open that picture. Try a JPEG or PNG.");
  }
  const k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(bmp.width * k));
  c.height = Math.max(1, Math.round(bmp.height * k));
  const g = c.getContext("2d");
  if (!g) throw new Error("This browser can't prepare the picture.");
  g.fillStyle = "#fff";
  g.fillRect(0, 0, c.width, c.height);
  g.imageSmoothingQuality = "high";
  g.drawImage(bmp, 0, 0, c.width, c.height);
  bmp.close();
  const out = await new Promise<Blob | null>((r) => c.toBlob(r, "image/jpeg", 0.9));
  if (!out) throw new Error("This browser can't prepare the picture.");
  return out;
}
